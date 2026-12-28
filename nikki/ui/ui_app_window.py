"""Nikki App Layer: The primary desktop application control center and companion hub.

Provides a full desktop application layer to configure basic functionalities,
control microphone and camera devices with live test previews, toggle desktop
avatar visibility (hide/show), manage AI models (STT, TTS, LLMs), run 1-click
system diagnostics and auto-fixes, and download external voice and model libraries
directly within the app with no technical knowledge required.
"""
from __future__ import annotations

from datetime import datetime, timedelta
import logging
import os
import re
import subprocess
import sys
import threading
import time
from unittest.mock import NonCallableMock

import numpy as np
from PySide6.QtCore import QPoint, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from nikki.ai import ollama_manager, threads
from nikki.companion import daily
from nikki.core import config, keystore, permissions, resources, settings, windows_privacy
from nikki.ui import ui_logo
from nikki.interaction import stt, tts, voice_interrupt
from nikki.perception import camera
from nikki.ui import theme, ui_hub_help, ui_hub_shell, ui_onboarding, ui_polish

_HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


def _safe_get_bool(name: str, default: bool) -> bool:
    if name in settings.SETTINGS:
        return settings.get_bool(name)
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _safe_get_str(name: str, default: str) -> str:
    if name in settings.SETTINGS:
        val = settings.get_str(name)
        return val if val else default
    raw = os.environ.get(name)
    return raw.strip() if raw and raw.strip() else default


class _CameraPreviewWidget(QLabel):
    """Widget displaying live camera frames with proper aspect ratio."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(320, 240)
        self.setStyleSheet("background-color: #000000; border-radius: 18px; color: #a1a1a8; font-size: 14px;")
        self.setText("Camera preview is off.\nPress Start preview to check your camera.")

    def update_frame(self, frame_bgr: np.ndarray) -> None:
        if frame_bgr is None or frame_bgr.size == 0:
            return
        import cv2

        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        bytes_per_line = ch * w
        qimg = QImage(rgb.data, w, h, bytes_per_line, QImage.Format_RGB888)
        pixmap = QPixmap.fromImage(qimg)
        scaled = pixmap.scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.setPixmap(scaled)

    def reset_view(self, message: str = "Camera preview is off.") -> None:
        self.clear()
        self.setText(message)


class SystemDoctorDialog(QDialog):
    """Comprehensive diagnostic scanner and 1-click auto-fixer for all Nikki services."""

    scan_finished = Signal(dict)
    fix_finished = Signal(bool, str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        from nikki.ui.ui_material import IconBadge
        from nikki.ui.ui_rows import Row, group

        self.setWindowTitle("Fix Problems")
        self.resize(600, 720)
        self.setMinimumSize(480, 520)
        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        layout.setContentsMargins(24, 24, 24, 20)

        header = QHBoxLayout()
        header.setSpacing(16)
        header.addWidget(IconBadge("repair", "blue", 52))
        title_col = QVBoxLayout()
        title_col.setSpacing(4)
        title = QLabel("Fix Problems")
        title.setStyleSheet("font-size: 24px; font-weight: 600;")
        subtitle = QLabel("Checks your microphone, voice, AI brain and camera, and fixes what it can.")
        subtitle.setObjectName("rowSub")
        subtitle.setWordWrap(True)
        title_col.addWidget(title)
        title_col.addWidget(subtitle)
        header.addLayout(title_col, 1)
        layout.addLayout(header)

        self._items = {}
        rows = []
        for key, icon, tone, label in (
            ("mic", "mic", "green", "Microphone"),
            ("voice", "speaker", "pink", "Nikki's voice"),
            ("stt", "talk", "blue", "Understanding your speech"),
            ("brain", "brain", "purple", "AI brain"),
            ("cam", "camera", "orange", "Camera"),
            ("mcp", "flash", "teal", "PC tools"),
            ("pc", "chart", "grey", "PC memory"),
        ):
            row = Row(icon, tone, label, "Checking…")
            row.setMinimumHeight(64)
            self._items[key] = {"frame": row, "title": row.title, "status": row.sub}
            rows.append(row)
        self._cards_layout = group(rows)
        layout.addLayout(self._cards_layout)

        self._progress = QProgressBar()
        self._progress.setVisible(False)
        self._progress.setTextVisible(False)
        self._progress.setFixedHeight(8)
        layout.addWidget(self._progress)

        self._status_summary = QLabel("Press \"Check everything\" to start.")
        self._status_summary.setObjectName("rowSub")
        self._status_summary.setWordWrap(True)
        layout.addWidget(self._status_summary)
        layout.addStretch()

        btn_box = QHBoxLayout()
        btn_box.setSpacing(10)
        self._scan_btn = QPushButton("Check everything")
        self._scan_btn.setCursor(Qt.PointingHandCursor)
        self._scan_btn.clicked.connect(self.run_diagnostics)
        btn_box.addWidget(self._scan_btn)
        btn_box.addStretch()
        close_btn = QPushButton("Close")
        close_btn.setProperty("variant", "text")
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(self.accept)
        btn_box.addWidget(close_btn)
        self._auto_fix_btn = QPushButton("Fix automatically")
        self._auto_fix_btn.setProperty("variant", "primary")
        self._auto_fix_btn.setCursor(Qt.PointingHandCursor)
        self._auto_fix_btn.clicked.connect(self.run_auto_fix)
        btn_box.addWidget(self._auto_fix_btn)
        layout.addLayout(btn_box)
        ui_polish.polish(self)

        self.scan_finished.connect(self._on_scan_finished)
        self.fix_finished.connect(self._on_fix_finished)

        QTimer.singleShot(200, self.run_diagnostics)

    def run_diagnostics(self) -> None:
        self._scan_btn.setEnabled(False)
        self._status_summary.setText("Checking… this takes a few seconds.")
        self._status_summary.setStyleSheet("color: #3b82f6;")

        def _do_scan():
            results = {}
            try:
                mics = stt.list_microphones()
                if windows_privacy.is_blocked(windows_privacy.MICROPHONE):
                    results["mic"] = (False, "Blocked by Windows privacy settings")
                else:
                    results["mic"] = (True, f"Working ({len(mics)} found)") if mics else (False, "No microphone found")
            except Exception as e:
                results["mic"] = (False, str(e)[:30])

            try:
                backend = tts.voice_backend()
                label = {"kokoro": "Kokoro", "omnivoice": "OmniVoice", "light": "Windows voice"}.get(backend)
                results["voice"] = (True, f"Working ({label})") if label else (False, "Voice not downloaded yet")
            except Exception:
                results["voice"] = (False, "Using the basic Windows voice")

            try:
                stt_ok = stt.ready()
                results["stt"] = (True, "Working") if stt_ok else (False, "Speech model not downloaded yet")
            except Exception as e:
                results["stt"] = (False, str(e)[:30])

            try:
                if ollama_manager.is_running():
                    alive, ping_ms = ollama_manager.ping()
                    models = ollama_manager.list_models()
                    if models:
                        results["brain"] = (True, f"Working (Ollama, {models[0]})")
                    else:
                        results["brain"] = (False, "Ollama has no AI model yet")
                else:
                    cur_key = keystore.get_secret("NIKKI_LLM_API_KEY") or os.getenv("NIKKI_LLM_API_KEY", "")
                    if cur_key and cur_key not in ("ollama", "lm-studio"):
                        results["brain"] = (True, "Working (cloud AI)")
                    else:
                        ollama_inst = ollama_manager.is_installed()
                        if ollama_inst:
                            results["brain"] = (False, "Ollama is stopped (Fix automatically starts it)")
                        else:
                            results["brain"] = (False, "Not set up: basic mode")
            except Exception as e:
                results["brain"] = (False, str(e)[:30])

            try:
                cams = camera.list_available_cameras(max_index=1)
                results["cam"] = (True, f"Working ({len(cams)} found)") if cams else (False, "No camera found (optional)")
            except Exception:
                results["cam"] = (False, "Camera unavailable")

            try:
                from nikki.core.mcp import MCPClient
                client = MCPClient.get_instance()
                active = client.list_active_tools()
                results["mcp"] = (True, f"Working ({len(active)} tools)")
            except Exception:
                results["mcp"] = (False, "Not available")

            try:
                total_ram = resources.total_ram_gb()
                avail_ram = resources.available_ram_gb()
                results["pc"] = (True, f"{avail_ram:.1f} of {total_ram:.1f} GB free")
            except Exception:
                results["pc"] = (True, "PC info ready")

            self.scan_finished.emit(results)

        threading.Thread(target=_do_scan, daemon=True).start()

    def _on_scan_finished(self, results: dict) -> None:
        self._scan_btn.setEnabled(True)
        issues_count = 0
        for key, (ok, text) in results.items():
            if key in self._items:
                lbl = self._items[key]["status"]
                lbl.setText(text)
                lbl.setStyleSheet("color: " + ("#10b981;" if ok else "#f59e0b;"))
                if not ok:
                    issues_count += 1

        if issues_count == 0:
            self._status_summary.setText("Everything looks good. All green.")
            self._status_summary.setStyleSheet("color: #10b981;")
            self._auto_fix_btn.setEnabled(False)
        else:
            noun = "problem" if issues_count == 1 else "problems"
            self._status_summary.setText(f"Found {issues_count} {noun}. Press Fix automatically to try fixing them.")
            self._status_summary.setStyleSheet("color: #f59e0b;")
            self._auto_fix_btn.setEnabled(True)

    def run_auto_fix(self) -> None:
        self._auto_fix_btn.setEnabled(False)
        self._progress.setVisible(True)
        self._progress.setValue(20)
        self._status_summary.setText("Fixing… (starting Ollama, preparing voice and speech)")

        def _do_fix():
            fixed_actions = []
            if ollama_manager.is_installed() and not ollama_manager.is_running():
                ok, msg = ollama_manager.start_ollama()
                if ok:
                    fixed_actions.append("Started Ollama Service")

            try:
                stt.preload()
                fixed_actions.append("Speech Recognition Loaded")
            except Exception:
                pass

            msg = ", ".join(fixed_actions) if fixed_actions else "Diagnostics verified"
            self.fix_finished.emit(True, msg)

        threading.Thread(target=_do_fix, daemon=True).start()

    def _on_fix_finished(self, ok: bool, msg: str) -> None:
        self._progress.setVisible(False)
        self._status_summary.setText(f"Done: {msg}")
        self._status_summary.setStyleSheet("color: #10b981;")
        self.run_diagnostics()


class NikkiAppWindow(QMainWindow):
    """Main Nikki App Layer Window."""

    frame_ready = Signal(object)
    speech_status_changed = Signal(str)
    message_received = Signal(str, str)
    mic_test_finished = Signal(str)
    tts_progress_updated = Signal(int, str)
    tts_finished = Signal(bool, str)
    stt_progress_updated = Signal(int, str)
    stt_finished = Signal(bool, str)
    llm_test_finished = Signal(bool, str, str)
    llm_models_fetched = Signal(bool, list, str)
    deps_progress_updated = Signal(str)
    deps_finished = Signal(bool, str)
    embed_finished = Signal(bool, str)

    ollama_status_checked = Signal(bool, str, list)
    ollama_pull_progress = Signal(int, str)
    ollama_pull_finished = Signal(bool, str)
    ollama_service_started = Signal(bool, str)
    model_statuses_probed = Signal(dict)
    cameras_found = Signal(list)
    companion_status_changed = Signal()
    mute_state_changed = Signal(bool)
    silent_mode_state_changed = Signal(bool)
    thread_state_changed = Signal(object)
    voice_interrupted = Signal(str)
    screen_visibility_changed = Signal(object)
    sensitive_window_changed = Signal(object)

    _instance: NikkiAppWindow | None = None

    @classmethod
    def get_instance(cls, bubble=None, worker=None) -> NikkiAppWindow:
        if cls._instance is None:
            cls._instance = NikkiAppWindow(bubble=bubble, worker=worker)
        elif bubble is not None or worker is not None:
            cls._instance._attach_companion(bubble=bubble, worker=worker)
        return cls._instance

    def __init__(self, bubble=None, worker=None, parent=None) -> None:
        super().__init__(parent)
        NikkiAppWindow._instance = self
        self._bubble = bubble
        self._worker = worker or (bubble.worker if bubble else None)
        self._connected_worker_bus = None
        self._worker_bus_subscriptions: list[tuple[str, object]] = []

        self.setWindowTitle("Nikki Hub")
        self.setWindowIcon(ui_logo.app_icon())
        self.resize(980, 740)
        self.setMinimumSize(860, 620)

        self._cam_timer = QTimer(self)
        self._cam_timer.timeout.connect(self._fetch_camera_frame)
        self._cam_capture = None
        self._cam_preview_running = False

        self._mic_level_timer = QTimer(self)
        self._mic_level_timer.timeout.connect(self._poll_mic_level)
        self._mic_test_thread: threading.Thread | None = None
        self._tab_level_meter = None

        self._last_spoken_text = ""
        self._last_speech_status = "idle"
        self._pending_typed_echo: list[str] = []
        self._screen_live = False
        self._screen_source = ""
        self._screen_detail = ""
        self._sensitive_window_info: dict | None = None
        self.model_statuses_probed.connect(self._apply_model_statuses)
        self.cameras_found.connect(self._fill_camera_devices)

        self._setup_ui()
        self._connect_signals()
        self._refresh_device_lists()
        self._sync_states_from_companion()
        action = getattr(self._bubble, "_conversation_action", None) if self._bubble is not None else None
        if action is not None:
            action.triggered.connect(lambda _on=False: self._sync_switches())

        if not os.environ.get("PYTEST_CURRENT_TEST"):
            QTimer.singleShot(1000, self._check_ollama_status_bg)

    def _setup_ui(self) -> None:
        pal = theme.current()
        self.setStyleSheet(
            "QMainWindow { background-color: #0b0f19; color: #f1f5f9; font-family: 'Segoe UI', system-ui, sans-serif; }"
            "QTabWidget::pane { border: 1px solid #1e293b; background: #0f172a; border-radius: 12px; }"
            "QTabBar::tab { background: #1e293b; color: #94a3b8; padding: 10px 20px; margin-right: 6px; border-top-left-radius: 8px; border-top-right-radius: 8px; font-weight: 600; font-size: 13px; }"
            "QTabBar::tab:selected { background: #6366f1; color: #ffffff; font-weight: bold; }"
            "QTabBar::tab:hover:!selected { background: #334155; color: #f8fafc; }"
            "QGroupBox { font-weight: bold; font-size: 13px; border: 1px solid #334155; border-radius: 10px; margin-top: 14px; padding-top: 16px; background-color: #1e293b; color: #f8fafc; }"
            "QGroupBox::title { subcontrol-origin: margin; left: 14px; padding: 0 6px; color: #a5b4fc; }"
            "QPushButton { background-color: #334155; color: #f8fafc; border: 1px solid #475569; border-radius: 8px; padding: 8px 16px; font-weight: 600; font-size: 12px; }"
            "QPushButton:hover { background-color: #475569; border-color: #818cf8; }"
            "QPushButton:pressed { background-color: #6366f1; color: #ffffff; }"
            "QPushButton:disabled { background-color: #1e293b; color: #64748b; border-color: #334155; }"
            "QLineEdit, QComboBox, QTextEdit { background: #0b0f19; color: #f8fafc; border: 1px solid #334155; border-radius: 8px; padding: 7px 10px; font-size: 13px; }"
            "QLineEdit:focus, QComboBox:focus, QTextEdit:focus { border: 1px solid #818cf8; }"
            "QProgressBar { border: 1px solid #334155; border-radius: 8px; text-align: center; background: #0b0f19; color: #f8fafc; font-size: 11px; font-weight: bold; }"
            "QProgressBar::chunk { background-color: #6366f1; border-radius: 7px; }"
            "QCheckBox { color: #e2e8f0; font-size: 13px; spacing: 8px; }"
            "QCheckBox::indicator { width: 18px; height: 18px; border-radius: 4px; border: 1px solid #475569; background-color: #0b0f19; }"
            "QCheckBox::indicator:checked { background-color: #6366f1; border-color: #6366f1; }"
            "QScrollArea { background: transparent; border: none; }"
            "QScrollArea > QWidget > QWidget { background: transparent; }"
            "QScrollBar:vertical { border: none; background: #0b0f19; width: 10px; border-radius: 5px; }"
            "QScrollBar::handle:vertical { background: #334155; min-height: 20px; border-radius: 5px; }"
            "QScrollBar::handle:vertical:hover { background: #475569; }"
        )

        central = QWidget(self)
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(18, 14, 18, 18)
        root_layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(10)
        header.addWidget(ui_logo.LogoBadge(36))

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_lbl = QLabel("Nikki Hub")
        title_lbl.setStyleSheet("font-size: 21px; font-weight: 800; color: #c4b5fd; letter-spacing: 0.5px;")

        status_sub_row = QHBoxLayout()
        status_sub_row.setSpacing(8)
        self._status_badge = QLabel("● Ready")
        self._status_badge.setStyleSheet("color: #10b981; font-weight: 700; font-size: 12px;")
        status_sub_row.addWidget(self._status_badge)

        self._header_brain_pill = QPushButton("Checking AI...")
        self._style_brain_pill(
            "QPushButton { background: #1e293b; color: #94a3b8; font-size: 11px; font-weight: 700; padding: 2px 10px; border-radius: 12px; border: 1px solid #334155; }"
            "QPushButton:hover { border-color: #818cf8; color: white; }"
        )
        self._header_brain_pill.setToolTip("Open AI setup")
        self._header_brain_pill.clicked.connect(lambda: self.tabs.setCurrentIndex(2))
        status_sub_row.addWidget(self._header_brain_pill)
        status_sub_row.addStretch()

        title_col.addWidget(title_lbl)
        title_col.addLayout(status_sub_row)
        header.addLayout(title_col)

        header.addStretch()

        self._doctor_btn = QPushButton("Check setup")
        self._doctor_btn.setStyleSheet(
            "QPushButton { background-color: #1e293b; color: #38bdf8; font-weight: 700; padding: 8px 14px; border-radius: 8px; border: 1px solid #0284c7; }"
            "QPushButton:hover { background-color: #0369a1; color: white; }"
        )
        self._doctor_btn.setToolTip("Check Nikki's microphone, voice, AI, and camera")
        self._doctor_btn.clicked.connect(self._open_system_doctor)
        header.addWidget(self._doctor_btn)

        self._avatar_toggle_btn = QPushButton("👁️ Hide Nikki")
        self._avatar_toggle_btn.setToolTip("Show or hide the floating desktop avatar overlay")
        self._avatar_toggle_btn.clicked.connect(self._toggle_avatar_visibility)
        header.addWidget(self._avatar_toggle_btn)

        self._talk_btn = QPushButton("🎙️ Talk")
        self._talk_btn.setStyleSheet(
            "QPushButton { background-color: #6366f1; color: #ffffff; font-weight: bold; padding: 9px 20px; border-radius: 9px; font-size: 13px; border: none; }"
            "QPushButton:hover { background-color: #4f46e5; }"
        )
        self._talk_btn.setToolTip("Click to speak with Nikki directly")
        self._talk_btn.clicked.connect(self._trigger_voice_talk)
        header.addWidget(self._talk_btn)

        self._quit_btn = QPushButton("✕ Quit Nikki")
        self._quit_btn.setStyleSheet(
            "QPushButton { background-color: #1e293b; color: #94a3b8; font-weight: 600; padding: 9px 14px; border-radius: 9px; border: 1px solid #334155; }"
            "QPushButton:hover { background-color: #ef4444; color: #ffffff; border-color: #dc2626; }"
        )
        self._quit_btn.setToolTip("Quit and exit Nikki completely")
        self._quit_btn.clicked.connect(self._on_quit_app)
        header.addWidget(self._quit_btn)

        root_layout.addLayout(header)

        self.tabs = QTabWidget()
        self.tabs.addTab(ui_hub_shell.LazyPage(lambda: self._build_chat_page(pal), tighten=True), "💬 Chat")
        self.tabs.addTab(ui_hub_shell.LazyPage(lambda: self._build_devices_page(pal), tighten=True), "🎛️ Devices")
        self.tabs.addTab(ui_hub_shell.LazyPage(lambda: self._build_models_page(pal), tighten=True), "🧠 AI Brain")
        self.tabs.addTab(ui_hub_shell.LazyPage(lambda: self._build_settings_page(pal), tighten=True), "⚙️ Settings")
        self.tabs.addTab(ui_hub_shell.LazyPage(lambda: ui_hub_help.build(self), tighten=True), "Help")
        root_layout.addWidget(self.tabs)
        ui_hub_shell.apply_shell(self)
        self._stashed_settings_menu_widget = self._detach_pending_settings_menu()
        self._screen_notice = QLabel("Screen: Idle (private)")
        self._screen_notice.setObjectName("screenVisibilityNotice")
        self._screen_notice.setTextFormat(Qt.PlainText)
        self._screen_notice.setWordWrap(True)
        self._refresh_screen_notice()
        tabs_parent = self.tabs.parentWidget()
        tabs_layout = tabs_parent.layout() if tabs_parent is not None else None
        if tabs_layout is not None:
            idx = tabs_layout.indexOf(self.tabs)
            tabs_layout.insertWidget(max(idx, 0), self._screen_notice)
        self._polish_widgets()

    def _polish_widgets(self) -> None:
        ui_polish.polish(self)

    def _persist_env_value(self, key: str, value: str) -> None:
        settings.save(key, value)

    def _apply_advanced(self) -> None:
        """Expert-only fields stay out of sight unless asked for, except the
        ones the chosen brain needs."""
        advanced = self._advanced_chk.isChecked()
        provider = self._llm_provider_combo.currentIndex()
        for widget in self._advanced_widgets:
            widget.setVisible(advanced)
        if provider == 3:
            self._llm_url_input.setVisible(True)
            self._advanced_widgets[0].setVisible(True)
        for widget in self._builtin_brain_widgets:
            widget.setVisible(advanced or provider == 4)
        from nikki.ui import ui_hub_brain

        ui_hub_brain.regroup_rows(self)

    def _scrolled(self, page: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(page)
        return scroll

    def _refresh_windows_privacy(self) -> None:
        rows = getattr(self, "_win_privacy_rows", None)
        if not rows:
            return
        for device, (lbl, fix_btn) in rows.items():
            state = windows_privacy.status(device)
            ok = state in (windows_privacy.ALLOWED, windows_privacy.UNKNOWN)
            lbl.setText(windows_privacy.explain(device, state))
            lbl.setStyleSheet("color: #10b981; font-size: 12px;" if ok else "color: #f59e0b; font-weight: 600; font-size: 12px;")
            fix_btn.setVisible(not ok)

    def _refresh_speaker_devices(self) -> None:
        combo = getattr(self, "_speaker_combo", None)
        if combo is None:
            return
        current = os.getenv("NIKKI_SPEAKER", "").strip()
        combo.blockSignals(True)
        combo.clear()
        combo.addItem("Windows default speaker", "")
        for _index, name in tts.list_speakers():
            combo.addItem(name, name)
        combo.setCurrentIndex(max(combo.findData(current), 0))
        combo.blockSignals(False)

    def _on_speaker_changed(self, _index: int) -> None:
        name = self._speaker_combo.currentData() or ""
        tts.set_output_device(name or None)
        self._persist_env_value("NIKKI_SPEAKER", name)
        self._refresh_voice_status()

    def _open_system_doctor(self) -> None:
        dlg = SystemDoctorDialog(self)
        dlg.exec()
        self._check_all_model_statuses()

    def _detach_pending_settings_menu(self) -> QWidget | None:
        """If ui_hub_shell._add_menu_pages injected menu rows into the unbuilt
        Settings LazyPage wrapper, park them in a hidden holder until Settings
        builds so they end up inside the scrollable Settings body without
        dangling QAction signal connections."""
        holder = self.tabs.widget(ui_hub_shell.SETTINGS_INDEX)
        if not isinstance(holder, ui_hub_shell.LazyPage):
            return None
        layout = holder.layout()
        if layout is None or layout.count() == 0:
            return None
        item = layout.takeAt(0)
        if item is None:
            return None
        parked = QWidget(self)
        parked.setVisible(False)
        if item.layout() is not None:
            item.layout().setParent(None)
            parked.setLayout(item.layout())
        elif item.widget() is not None:
            box = QVBoxLayout(parked)
            box.setContentsMargins(0, 0, 0, 0)
            box.addWidget(item.widget())
        else:
            return None
        return parked

    def _build_chat_page(self, pal: theme.Palette) -> QWidget:
        page = self._build_assistant_tab(pal)
        self._sync_switches()
        last = getattr(self, "_last_model_statuses", None)
        if last is not None:
            self._apply_model_statuses(last)
        return page

    def _build_devices_page(self, pal: theme.Palette) -> QWidget:
        page = self._build_devices_tab(pal)
        self._refresh_mic_devices()
        self._refresh_speaker_devices()
        self._sync_switches()
        return page

    def _build_models_page(self, pal: theme.Palette) -> QWidget:
        page = self._build_models_tab(pal)
        self._sync_brain_config()
        self._sync_stt_widgets()
        last = getattr(self, "_last_model_statuses", None)
        if last is not None:
            self._apply_model_statuses(last)
        return page

    def _build_settings_page(self, pal: theme.Palette) -> QWidget:
        tab = self._build_settings_tab(pal)
        stashed = getattr(self, "_stashed_settings_menu_widget", None)
        tab_layout = tab.layout() if tab is not None else None
        if stashed is not None and tab_layout is not None:
            self._stashed_settings_menu_widget = None
            stashed.setVisible(True)
            tab_layout.insertWidget(max(tab_layout.count() - 1, 0), stashed)
        self._sync_switches()
        self._refresh_permissions()
        return self._scrolled(tab)

    def _build_assistant_tab(self, pal: theme.Palette) -> QWidget:
        from nikki.ui import ui_hub_chat

        return ui_hub_chat.build(self)

    def _repeat_last_reply(self) -> None:
        if self._last_spoken_text:
            tts.say(self._last_spoken_text)
        else:
            tts.say("Hello! I'm Nikki, ready whenever you are.")

    def _build_devices_tab(self, pal: theme.Palette) -> QWidget:
        from nikki.ui import ui_hub_devices

        return ui_hub_devices.build(self)

    def _build_models_tab(self, pal: theme.Palette) -> QWidget:
        from nikki.ui import ui_hub_brain

        return ui_hub_brain.build(self)

    _PERMISSION_ICONS = {
        "win_control": ("window", "blue"), "browser_tabs": ("tasks", "teal"), "browser_agent": ("tasks", "orange"),
        "personal_info": ("lock", "purple"), "mic_access": ("mic", "green"), "camera_access": ("camera", "orange"),
        "screen_inspection": ("screen", "pink"), "network_lookup": ("search", "blue"),
    }

    def _build_settings_tab(self, pal: theme.Palette) -> QWidget:
        from nikki.ui.ui_rows import LinkRow, Row, SwitchGroup, SwitchRow, group, section

        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(0, 0, 10, 16)
        layout.setSpacing(6)

        layout.addWidget(section("About you"))
        self._user_name_input = QLineEdit()
        self._user_name_input.setText(config.owner_name())
        self._user_name_input.setMinimumWidth(280)
        self._city_input = QLineEdit()
        self._city_input.setPlaceholderText("e.g. Hyderabad, London, Tokyo")
        self._city_input.setText(config.home_location())
        self._city_input.setMinimumWidth(280)
        name_row = Row("person", "purple", "Your name", "What Nikki calls you")
        name_row.trail(self._user_name_input)
        city_row = Row("home", "blue", "Your city", "For weather and local news")
        city_row.trail(self._city_input)
        save_prof_btn = QPushButton("Save")
        save_prof_btn.setProperty("variant", "primary")
        save_prof_btn.setCursor(Qt.PointingHandCursor)
        save_prof_btn.clicked.connect(self._on_save_profile)
        city_row.trail(save_prof_btn)
        layout.addLayout(group([name_row, city_row]))

        from nikki.core import permissions as perms_mod
        layout.addSpacing(12)
        layout.addWidget(section("What Nikki can access"))
        self._perm_chks: dict[str, QCheckBox] = {}
        current_perms = perms_mod.get_all_permissions()
        perm_rows = []
        for p_key, p_meta in perms_mod.PERMISSION_METADATA.items():
            icon, tone = self._PERMISSION_ICONS.get(p_key, ("shield", "grey"))
            row = SwitchRow(icon, tone, p_meta["title"], p_meta["description"])
            row.switch.setChecked(current_perms.get(p_key, False))
            row.switch.toggled.connect(
                lambda val, k=p_key, sw=row.switch: self._on_permission_toggled(k, val, sw)
            )
            self._perm_chks[p_key] = row.switch
            if p_key == "network_lookup":
                self._lookup_row = row
                row.switch.toggled.connect(self._refresh_lookup_status)
            perm_rows.append(row)
        self._refresh_lookup_status()
        explain = LinkRow("info", "grey", "Explain each permission", "What each one lets Nikki do")
        explain.clicked.connect(self._on_open_permissions_dialog)
        layout.addLayout(group(perm_rows + [explain]))

        layout.addSpacing(12)
        layout.addWidget(section("Windows privacy"))
        self._win_privacy_rows: dict[str, tuple[QLabel, QPushButton]] = {}
        win_rows = []
        for device, icon, tone, title in ((windows_privacy.MICROPHONE, "mic", "green", "Microphone"),
                                          (windows_privacy.CAMERA, "camera", "orange", "Camera")):
            row = Row(icon, tone, title, "Checking…")
            fix_btn = row.trail(QPushButton("Open Windows settings"))
            fix_btn.setCursor(Qt.PointingHandCursor)
            fix_btn.clicked.connect(lambda _=False, d=device: windows_privacy.open_settings(d))
            self._win_privacy_rows[device] = (row.sub, fix_btn)
            win_rows.append(row)
        recheck = LinkRow("sync", "blue", "Check Windows again", "Windows can block a device even when Nikki is allowed",
                          trailing="")
        recheck.clicked.connect(self._refresh_windows_privacy)
        layout.addLayout(group(win_rows + [recheck]))
        self._refresh_windows_privacy()

        app_layout = SwitchGroup(layout, "Preferences", {
            "closing": ("window", "blue"), "screen": ("screen", "teal"), "interrupt": ("mic", "green"),
            "thinking": ("speaker", "purple"), "front": ("window", "amber"),
            "conversation": ("bulb", "pink"), "volume": ("speaker", "teal"), "silent": ("speaker", "amber"),
        })

        self._silent_mode_chk = QCheckBox("Silent mode: do what I say, but reply in text instead of speaking")
        self._silent_mode_chk.setToolTip('She still listens and acts; say "silent mode" or "speak again" to switch by voice')
        self._silent_mode_chk.setChecked(settings.get_bool("NIKKI_SILENT_MODE"))
        self._silent_mode_chk.toggled.connect(self._on_toggle_silent_mode)
        app_layout.addWidget(self._silent_mode_chk)

        self._tray_close_chk = QCheckBox("Closing this window keeps Nikki running in the background")
        self._tray_close_chk.setChecked(settings.get_bool("NIKKI_CLOSE_TO_TRAY"))
        self._tray_close_chk.toggled.connect(lambda val: self._persist_env_toggle("NIKKI_CLOSE_TO_TRAY", val))
        app_layout.addWidget(self._tray_close_chk)

        self._proactive_vision_chk = QCheckBox("Let Nikki comment on my screen without being asked")
        self._proactive_vision_chk.setChecked(settings.get_bool("NIKKI_PROACTIVE_VISION"))
        self._proactive_vision_chk.toggled.connect(self._on_toggle_proactive_vision)
        app_layout.addWidget(self._proactive_vision_chk)

        self._voice_interrupt_chk = QCheckBox("Let me interrupt Nikki by talking (works best with a headset)")
        self._voice_interrupt_chk.setChecked(settings.get_bool("NIKKI_VOICE_INTERRUPT"))
        self._voice_interrupt_chk.toggled.connect(self._on_toggle_voice_interrupt)
        app_layout.addWidget(self._voice_interrupt_chk)

        self._thinking_sounds_chk = QCheckBox("Play thinking sounds while preparing a reply")
        self._thinking_sounds_chk.setToolTip("Short warm filler sound when a reply takes a moment")
        self._thinking_sounds_chk.setChecked(settings.get_bool("NIKKI_THINKING_SOUNDS"))
        self._thinking_sounds_chk.toggled.connect(lambda val: self._persist_env_toggle("NIKKI_THINKING_SOUNDS", val))
        app_layout.addWidget(self._thinking_sounds_chk)

        self._app_awareness_chk = QCheckBox("Notice which app is in front")
        self._app_awareness_chk.setToolTip("Lets Nikki adapt focus mode and app context awareness")
        self._app_awareness_chk.setChecked(settings.get_bool("NIKKI_APP_AWARENESS"))
        self._app_awareness_chk.toggled.connect(lambda val: self._persist_env_toggle("NIKKI_APP_AWARENESS", val))
        app_layout.addWidget(self._app_awareness_chk)

        self._passive_memory_chk = QCheckBox("Remember facts from conversation automatically")
        self._passive_memory_chk.setToolTip("Pick up facts like your name, city, or preferences passively")
        self._passive_memory_chk.setChecked(settings.get_bool("NIKKI_PASSIVE_MEMORY"))
        self._passive_memory_chk.toggled.connect(lambda val: self._persist_env_toggle("NIKKI_PASSIVE_MEMORY", val))
        app_layout.addWidget(self._passive_memory_chk)

        self._duck_listening_chk = QCheckBox("Lower other apps' volume while listening")
        self._duck_listening_chk.setToolTip("Ducks music or video volume while Nikki listens for your voice")
        self._duck_listening_chk.setChecked(settings.get_bool("NIKKI_DUCK_WHILE_LISTENING"))
        self._duck_listening_chk.toggled.connect(lambda val: self._persist_env_toggle("NIKKI_DUCK_WHILE_LISTENING", val))
        app_layout.addWidget(self._duck_listening_chk)

        self._behavior_preset_combo = QComboBox()
        for preset_key, preset_label in (
            ("quiet", "Quiet"),
            ("balanced", "Balanced"),
            ("playful", "Playful"),
            ("very_social", "Very social"),
        ):
            self._behavior_preset_combo.addItem(preset_label, preset_key)
        self._behavior_preset_combo.setMinimumWidth(180)
        self._behavior_preset_combo.currentIndexChanged.connect(self._on_behavior_preset_changed)
        preset_row = Row("person", "purple", "Companion behavior preset", "Balances how often Nikki speaks and fidgets")
        preset_row.trail(self._behavior_preset_combo)
        app_layout.addWidget(preset_row)

        open_logs = LinkRow("folder", "orange", "Open logs and data folder", "", trailing="open")
        open_logs.clicked.connect(self._on_open_logs)
        app_layout.addWidget(open_logs)

        live_layout = SwitchGroup(layout, "On-screen help and task controls", {
            "overlay": ("palette", "purple"),
            "double-esc": ("warning", "orange"),
            "clause": ("mic", "blue"),
            "hud": ("window", "teal"),
            "cursor": ("moves", "blue"),
        })

        self._agent_cursor_speed_combo = QComboBox()
        for speed_key, speed_label in (("slow", "Slow"), ("normal", "Normal"), ("fast", "Fast")):
            self._agent_cursor_speed_combo.addItem(speed_label, speed_key)
        self._agent_cursor_speed_combo.setMinimumWidth(160)
        cur_speed = _safe_get_str("NIKKI_AGENT_CURSOR_SPEED", "normal").lower()
        speed_idx = self._agent_cursor_speed_combo.findData(cur_speed)
        self._agent_cursor_speed_combo.setCurrentIndex(speed_idx if speed_idx >= 0 else 1)
        self._agent_cursor_speed_combo.currentIndexChanged.connect(self._on_agent_cursor_speed_changed)
        speed_row = Row("moves", "blue", "Pointer speed", "How quickly Nikki moves the pointer while helping")
        speed_row.trail(self._agent_cursor_speed_combo)
        live_layout.addWidget(speed_row)

        self._overlay_enabled_chk = QCheckBox("Show on-screen coaching and text overlays")
        self._overlay_enabled_chk.setToolTip("Display live visual circles, arrows, checklists, and text callouts on screen")
        self._overlay_enabled_chk.setChecked(_safe_get_bool("NIKKI_OVERLAY_ENABLED", True))
        self._overlay_enabled_chk.toggled.connect(self._on_overlay_enabled_toggled)
        live_layout.addWidget(self._overlay_enabled_chk)

        self._overlay_text_color_input = QLineEdit()
        self._overlay_text_color_input.setPlaceholderText("#FFFFFF")
        self._overlay_text_color_input.setMaximumWidth(130)
        self._overlay_text_color_input.setText(_safe_get_str("NIKKI_OVERLAY_TEXT_COLOR", "#FFFFFF"))
        self._overlay_text_color_input.textChanged.connect(
            lambda txt: self._on_overlay_color_text_changed("NIKKI_OVERLAY_TEXT_COLOR", txt)
        )
        self._overlay_text_color_input.editingFinished.connect(
            lambda: self._on_overlay_color_committed("NIKKI_OVERLAY_TEXT_COLOR", self._overlay_text_color_input, "#FFFFFF")
        )
        self._overlay_text_pick_btn = QPushButton("Pick")
        self._overlay_text_pick_btn.setCursor(Qt.PointingHandCursor)
        self._overlay_text_pick_btn.clicked.connect(
            lambda: self._pick_overlay_color("NIKKI_OVERLAY_TEXT_COLOR", self._overlay_text_color_input, alpha=False)
        )
        fg_row = Row("palette", "purple", "Overlay text color", "Default text color for coaching and text cards")
        fg_row.trail(self._overlay_text_color_input)
        fg_row.trail(self._overlay_text_pick_btn)
        live_layout.addWidget(fg_row)

        self._overlay_bg_color_input = QLineEdit()
        self._overlay_bg_color_input.setPlaceholderText("#0F172AD9")
        self._overlay_bg_color_input.setMaximumWidth(130)
        self._overlay_bg_color_input.setText(_safe_get_str("NIKKI_OVERLAY_BG_COLOR", "#0F172AD9"))
        self._overlay_bg_color_input.textChanged.connect(
            lambda txt: self._on_overlay_color_text_changed("NIKKI_OVERLAY_BG_COLOR", txt)
        )
        self._overlay_bg_color_input.editingFinished.connect(
            lambda: self._on_overlay_color_committed("NIKKI_OVERLAY_BG_COLOR", self._overlay_bg_color_input, "#0F172AD9")
        )
        self._overlay_bg_pick_btn = QPushButton("Pick")
        self._overlay_bg_pick_btn.setCursor(Qt.PointingHandCursor)
        self._overlay_bg_pick_btn.clicked.connect(
            lambda: self._pick_overlay_color("NIKKI_OVERLAY_BG_COLOR", self._overlay_bg_color_input, alpha=True)
        )
        bg_row = Row("palette", "teal", "Overlay background color", "Background hex color (#RRGGBB or #RRGGBBAA) for overlay cards")
        bg_row.trail(self._overlay_bg_color_input)
        bg_row.trail(self._overlay_bg_pick_btn)
        live_layout.addWidget(bg_row)

        self._vision_advanced_btn = QPushButton("Show technical vision setup")
        self._vision_advanced_btn.setCheckable(True)
        self._vision_advanced_btn.toggled.connect(self._set_vision_advanced_visible)
        live_layout.addWidget(self._vision_advanced_btn)
        self._vision_advanced_box = QWidget()
        vision_advanced_layout = QVBoxLayout(self._vision_advanced_box)
        vision_advanced_layout.setContentsMargins(12, 0, 0, 0)
        vision_advanced_layout.setSpacing(8)
        self._vision_advanced_box.setVisible(False)
        live_layout.addWidget(self._vision_advanced_box)

        self._yolo_controls_chk = QCheckBox("Use a local visual-control model")
        self._yolo_controls_chk.setToolTip(
            "Use your GUI-trained YOLO weights only when UI Automation cannot identify controls"
        )
        self._yolo_controls_chk.setChecked(_safe_get_bool("NIKKI_YOLO_CONTROLS", False))
        self._yolo_controls_chk.toggled.connect(self._on_yolo_controls_toggled)
        vision_advanced_layout.addWidget(self._yolo_controls_chk)

        self._yolo_model_input = QLineEdit()
        self._yolo_model_input.setPlaceholderText(r"C:\models\gui-controls.pt")
        self._yolo_model_input.setText(_safe_get_str("NIKKI_YOLO_MODEL", ""))
        self._yolo_model_input.setMinimumWidth(260)
        self._yolo_model_input.editingFinished.connect(self._on_yolo_model_committed)
        yolo_row = Row(
            "screen",
            "teal",
            "Local model file",
            "Optional .pt model used only on this PC",
        )
        yolo_row.trail(self._yolo_model_input)
        vision_advanced_layout.addWidget(yolo_row)
        self._yolo_status_label = QLabel()
        self._yolo_status_label.setWordWrap(True)
        vision_advanced_layout.addWidget(self._yolo_status_label)
        self._update_yolo_status()

        self._double_esc_kill_chk = QCheckBox("Press Esc twice to stop all tasks")
        self._double_esc_kill_chk.setToolTip("Press Esc twice quickly anywhere to stop all running tasks immediately")
        self._double_esc_kill_chk.setChecked(_safe_get_bool("NIKKI_DOUBLE_ESC_KILL", True))
        self._double_esc_kill_chk.toggled.connect(lambda val: self._persist_env_toggle("NIKKI_DOUBLE_ESC_KILL", val))
        live_layout.addWidget(self._double_esc_kill_chk)

        self._stream_clauses_chk = QCheckBox("Start after the first part of a spoken request")
        self._stream_clauses_chk.setToolTip("Nikki can begin the first clear step while you finish speaking")
        self._stream_clauses_chk.setChecked(_safe_get_bool("NIKKI_STREAM_CLAUSES", True))
        self._stream_clauses_chk.toggled.connect(lambda val: self._persist_env_toggle("NIKKI_STREAM_CLAUSES", val))
        live_layout.addWidget(self._stream_clauses_chk)

        self._hud_pinned_chk = QCheckBox("Keep task controls visible")
        self._hud_pinned_chk.setToolTip("Keep the small floating task-control bar visible between tasks")
        self._hud_pinned_chk.setChecked(_safe_get_bool("NIKKI_HUD_PINNED", False))
        self._hud_pinned_chk.toggled.connect(self._on_hud_pinned_toggled)
        live_layout.addWidget(self._hud_pinned_chk)
        from nikki.ui.ui_hub_shell import TASKS_INDEX

        action_row = QWidget()
        actions = QHBoxLayout(action_row)
        actions.setContentsMargins(0, 0, 0, 0)
        self._test_overlay_btn = QPushButton("Test Overlay")
        self._test_overlay_btn.clicked.connect(self._preview_coaching_overlay)
        self._reset_overlay_colors_btn = QPushButton("Reset Colors")
        self._reset_overlay_colors_btn.clicked.connect(self._reset_overlay_colors)
        actions.addWidget(self._test_overlay_btn)
        actions.addWidget(self._reset_overlay_colors_btn)
        self._open_desktop_controls_btn = QPushButton("Open voice & desktop controls")
        self._open_desktop_controls_btn.clicked.connect(
            lambda _checked=False: self.tabs.setCurrentIndex(TASKS_INDEX)
        )
        self._open_help_try_btn = QPushButton("Open help & examples")
        self._open_help_try_btn.clicked.connect(lambda _checked=False: self.tabs.setCurrentIndex(4))
        actions.addWidget(self._open_desktop_controls_btn)
        actions.addWidget(self._open_help_try_btn)
        live_layout.addWidget(action_row)

        layout.addStretch()

        return tab

    def _talk_hotkey_label(self) -> str:
        from nikki.interaction import talk_hotkey
        spec = talk_hotkey.spec_from_env()
        return talk_hotkey.display(spec) if spec else "the talk hotkey (currently off)"

    def show_guide(self) -> None:
        self.tabs.setCurrentIndex(4)

    def run_onboarding(self) -> None:
        open_setup = getattr(self._bubble, "_show_setup", None) if self._bubble is not None else None
        dlg = ui_onboarding.OnboardingWizard(self, open_setup=open_setup)
        dlg.exec()
        self._refresh_permissions()
        self._refresh_device_lists()
        self._check_all_model_statuses()

    def _execute_guide_prompt(self, prompt: str) -> None:
        self.tabs.setCurrentIndex(0)
        self._send_user_message(prompt)

    def _connect_signals(self) -> None:
        self.frame_ready.connect(self._on_camera_frame_ready)
        self.speech_status_changed.connect(self._on_speech_status_changed)
        self.message_received.connect(self._append_chat_message)
        self.mic_test_finished.connect(self._on_mic_test_done)
        self.tts_progress_updated.connect(self._update_tts_progress)
        self.tts_finished.connect(self._on_tts_done)
        self.stt_progress_updated.connect(self._update_stt_progress)
        self.stt_finished.connect(self._on_stt_done)
        self.llm_test_finished.connect(self._on_llm_test_done)
        self.llm_models_fetched.connect(self._on_llm_models_fetched)
        self.deps_progress_updated.connect(self._update_deps_progress)
        self.deps_finished.connect(self._on_bootstrapper_done)
        self.embed_finished.connect(self._on_embed_done)

        self.ollama_status_checked.connect(self._on_ollama_status_updated)
        self.ollama_pull_progress.connect(self._on_ollama_pull_progress)
        self.ollama_pull_finished.connect(self._on_ollama_pull_finished)
        self.ollama_service_started.connect(self._on_ollama_service_started)
        self.companion_status_changed.connect(self._refresh_companion_status)
        self.mute_state_changed.connect(self._on_external_mute_changed)
        self.silent_mode_state_changed.connect(self._on_external_mute_changed)
        self.thread_state_changed.connect(self._on_thread_state_changed)
        self.voice_interrupted.connect(self._on_voice_interrupted_ui)
        self.screen_visibility_changed.connect(self._on_screen_visibility_changed)
        self.sensitive_window_changed.connect(self._on_sensitive_window_changed)

        if hasattr(self, "tabs"):
            self.tabs.currentChanged.connect(self._on_tab_changed)

        self._connect_worker_bus()

    def _attach_companion(self, bubble=None, worker=None) -> None:
        if bubble is not None:
            self._bubble = bubble
        resolved_worker = worker or (getattr(bubble, "worker", None) if bubble is not None else None)
        if resolved_worker is not None:
            self._worker = resolved_worker
        self._connect_worker_bus()
        if hasattr(self, "tabs"):
            self._sync_states_from_companion()

    def _connect_worker_bus(self) -> None:
        bus = getattr(self._worker, "bus", None) if self._worker is not None else None
        if bus is self._connected_worker_bus:
            return
        old_bus = self._connected_worker_bus
        if old_bus is not None and hasattr(old_bus, "unsubscribe"):
            for event_name, callback in self._worker_bus_subscriptions:
                old_bus.unsubscribe(event_name, callback)
        self._worker_bus_subscriptions = []
        self._connected_worker_bus = bus
        if bus is None or not hasattr(bus, "subscribe"):
            return

        callbacks = {
            "state_changed": lambda status, **_: self.speech_status_changed.emit(status),
            "user_said": self._on_bus_user_said,
            "nikki_said": lambda text, **_: self.message_received.emit("nikki", text),
            "emotion_update": lambda **_kw: self.companion_status_changed.emit(),
            "llm_emotion": lambda **_kw: self.companion_status_changed.emit(),
            "mute_changed": lambda muted=False, **_: self.mute_state_changed.emit(bool(muted)),
            "silent_mode_changed": lambda on=False, **_: self.silent_mode_state_changed.emit(bool(on)),
            "thread_opened": lambda **kw: self.thread_state_changed.emit({"event": "opened", **kw}),
            "thread_closed": lambda **kw: self.thread_state_changed.emit({"event": "closed", **kw}),
            "user_interrupted": lambda source="tap", **_: self.voice_interrupted.emit(str(source or "tap")),
            "screen_visibility_changed": lambda **kw: self.screen_visibility_changed.emit(kw),
            "sensitive_window": lambda **kw: self.sensitive_window_changed.emit(kw),
        }
        for event_name, callback in callbacks.items():
            bus.subscribe(event_name, callback)
            self._worker_bus_subscriptions.append((event_name, callback))

    def _disconnect_worker_bus(self) -> None:
        bus = self._connected_worker_bus
        if bus is not None and hasattr(bus, "unsubscribe"):
            for event_name, callback in self._worker_bus_subscriptions:
                try:
                    bus.unsubscribe(event_name, callback)
                except Exception:
                    pass
        self._worker_bus_subscriptions = []
        self._connected_worker_bus = None

    def _set_vision_advanced_visible(self, visible: bool) -> None:
        self._vision_advanced_box.setVisible(visible)
        self._vision_advanced_btn.setText(
            "Hide technical vision setup" if visible else "Show technical vision setup"
        )

    def _on_camera_frame_ready(self, frame: object) -> None:
        preview = getattr(self, "_cam_preview", None)
        if preview is not None:
            preview.update_frame(frame)

    def _sync_states_from_companion(self) -> None:
        self._sync_switches()
        self._sync_brain_config()
        voice_chk = getattr(self, "_voice_interrupt_chk", None)
        if voice_chk is not None:
            voice_chk.blockSignals(True)
            voice_chk.setChecked(settings.get_bool("NIKKI_VOICE_INTERRUPT"))
            voice_chk.blockSignals(False)

        self._refresh_companion_status()
        self._refresh_companion_continuity()
        self._refresh_pending_thread()
        self._check_all_model_statuses()

    def _sync_brain_config(self) -> None:
        provider_combo = getattr(self, "_llm_provider_combo", None)
        if provider_combo is None:
            return
        current_url = os.getenv("NIKKI_LLM_BASE_URL", "").strip()
        current_model = os.getenv("NIKKI_LLM_MODEL", "").strip()
        current_key = keystore.get_secret("NIKKI_LLM_API_KEY") or os.getenv("NIKKI_LLM_API_KEY", "")
        current_backend = os.getenv("NIKKI_LLM_BACKEND", "cloud").strip().lower()

        if "11434" in current_url or "ollama" in current_url.lower():
            prov_idx = 0
        elif "1234" in current_url:
            prov_idx = 1
        elif current_backend == "local":
            prov_idx = 4
        elif current_url and "googleapis.com" not in current_url:
            prov_idx = 3
        elif current_key or "googleapis.com" in current_url:
            prov_idx = 2
        else:
            prov_idx = 0

        provider_combo.blockSignals(True)
        provider_combo.setCurrentIndex(prov_idx)
        provider_combo.blockSignals(False)
        ollama_card = getattr(self, "_ollama_card", None)
        if ollama_card is not None:
            ollama_card.setVisible(prov_idx == 0)
        get_key_btn = getattr(self, "_get_key_btn", None)
        if get_key_btn is not None:
            get_key_btn.setVisible(prov_idx == 2)

        url_input = getattr(self, "_llm_url_input", None)
        model_input = getattr(self, "_llm_model_input", None)
        if prov_idx == 2:
            if url_input is not None:
                url_input.setText(current_url or "https://generativelanguage.googleapis.com/v1beta/openai")
            if model_input is not None:
                model_input.setText(current_model or "gemini-2.5-flash")
        elif prov_idx == 4:
            if url_input is not None:
                url_input.setText(current_url or "http://127.0.0.1:9379/v1")
            if model_input is not None:
                model_input.setText(current_model or "gemma4-e2b")
        elif prov_idx == 1:
            if url_input is not None:
                url_input.setText(current_url or "http://127.0.0.1:1234/v1")
            if model_input is not None:
                model_input.setText(current_model or "local-model")
        else:
            if url_input is not None:
                url_input.setText(current_url or "http://127.0.0.1:11434/v1")
            if model_input is not None:
                model_input.setText(current_model or "llama3.2:3b")

        api_key_input = getattr(self, "_api_key_input", None)
        if current_key and api_key_input is not None:
            api_key_input.setText(current_key)

        backend_combo = getattr(self, "_llm_backend_combo", None)
        if backend_combo is not None:
            b_idx = backend_combo.findData(current_backend)
            backend_combo.setCurrentIndex(b_idx if b_idx >= 0 else 0)
        resp_combo = getattr(self, "_response_length_combo", None)
        if resp_combo is not None:
            cur_len = os.getenv("NIKKI_RESPONSE_LENGTH", "short").strip().lower()
            r_idx = resp_combo.findData(cur_len)
            resp_combo.setCurrentIndex(r_idx if r_idx >= 0 else 0)

        embed_chk = getattr(self, "_embed_recall_chk", None)
        if embed_chk is not None:
            embed_chk.blockSignals(True)
            embed_chk.setChecked(os.getenv("NIKKI_EMBED_RECALL", "false").strip().lower() == "true")
            embed_chk.blockSignals(False)

        if hasattr(self, "_advanced_chk") and hasattr(self, "_advanced_widgets") and hasattr(self, "_builtin_brain_widgets"):
            self._apply_advanced()

    def _on_speech_status_changed(self, status: str) -> None:
        colors = {
            "idle": ("● Ready", "#10b981"),
            "listening": ("🎙️ Listening...", "#3b82f6"),
            "thinking": ("⚡ Thinking...", "#f59e0b"),
            "speaking": ("🔊 Speaking", "#8b5cf6"),
            "reacting": ("✨ Reacting", "#ec4899"),
        }
        text, color = colors.get(status, ("● Active", "#10b981"))
        self._status_badge.setText(text)
        self._status_badge.setStyleSheet(f"color: {color}; font-weight: 700; font-size: 12px;")
        if status == "listening":
            self._mic_level_timer.start(50)
        else:
            self._mic_level_timer.stop()
            meter = getattr(self, "_mic_meter", None)
            if meter is not None:
                meter.setValue(0)
        self._refresh_companion_status(status=status)

    def _publish_bus(self, event_name: str, **payload) -> None:
        bus = getattr(self._worker, "bus", None) if self._worker is not None else None
        if bus is not None and not isinstance(bus, NonCallableMock) and callable(getattr(bus, "publish", None)):
            try:
                bus.publish(event_name, **payload)
            except Exception:
                pass

    def _on_screen_visibility_changed(self, payload: object) -> None:
        if not isinstance(payload, dict):
            return
        self._screen_live = bool(payload.get("live", False))
        self._screen_source = str(payload.get("source") or "").strip()
        self._screen_detail = str(payload.get("detail") or "").strip()
        self._refresh_screen_notice()

    def _on_sensitive_window_changed(self, payload: object) -> None:
        if not isinstance(payload, dict):
            return
        if bool(payload.get("sensitive", False)):
            self._sensitive_window_info = dict(payload)
        else:
            self._sensitive_window_info = None
        self._refresh_screen_notice()

    def _refresh_screen_notice(self) -> None:
        lbl = getattr(self, "_screen_notice", None)
        if lbl is None:
            return
        info = getattr(self, "_sensitive_window_info", None)
        if info and info.get("sensitive"):
            app = str(info.get("app") or "window").strip()
            reason = str(info.get("reason") or info.get("category") or "sensitive context").strip()
            blocked = bool(info.get("blocked", False))
            prefix = "Blocked sensitive window" if blocked else "Sensitive window detected"
            lbl.setText(f"{prefix} ({app}): {reason}")
            bg, fg, border = ("#450a0a", "#fecaca", "#ef4444") if blocked else ("#451a03", "#fcd34d", "#f59e0b")
            lbl.setStyleSheet(
                f"#screenVisibilityNotice {{ background: {bg}; color: {fg}; border: 1px solid {border}; border-radius: 8px; padding: 6px 12px; font-size: 12px; font-weight: 600; }}"
            )
            return
        if getattr(self, "_screen_live", False):
            src = getattr(self, "_screen_source", "") or "screen"
            detail = getattr(self, "_screen_detail", "")
            text = f"Screen Live · {src}" + (f" — {detail}" if detail else "")
            lbl.setText(text)
            lbl.setStyleSheet(
                "#screenVisibilityNotice { background: #064e3b; color: #6ee7b7; border: 1px solid #10b981; border-radius: 8px; padding: 6px 12px; font-size: 12px; font-weight: 600; }"
            )
            return
        lbl.setText("Screen: Idle (private)")
        lbl.setStyleSheet(
            "#screenVisibilityNotice { background: #1e293b; color: #94a3b8; border: 1px solid #334155; border-radius: 8px; padding: 6px 12px; font-size: 12px; font-weight: 600; }"
        )

    def _on_agent_cursor_speed_changed(self, _index: int) -> None:
        speed = self._agent_cursor_speed_combo.currentData() or "normal"
        settings.save("NIKKI_AGENT_CURSOR_SPEED", str(speed))

    def _on_yolo_controls_toggled(self, checked: bool) -> None:
        settings.save("NIKKI_YOLO_CONTROLS", bool(checked))
        from nikki.perception import yolo_controls

        yolo_controls.reset_cache()
        self._update_yolo_status()

    def _on_yolo_model_committed(self) -> None:
        model_path = self._yolo_model_input.text().strip()
        settings.save("NIKKI_YOLO_MODEL", model_path)
        from nikki.perception import yolo_controls

        yolo_controls.reset_cache()
        self._update_yolo_status()

    def _update_yolo_status(self) -> None:
        import importlib.util
        from pathlib import Path

        label = getattr(self, "_yolo_status_label", None)
        if label is None:
            return
        enabled = bool(getattr(self, "_yolo_controls_chk", None) and self._yolo_controls_chk.isChecked())
        raw_path = self._yolo_model_input.text().strip() if hasattr(self, "_yolo_model_input") else ""
        if not enabled:
            text, color = "YOLO fallback is off; UI Automation and OCR remain active.", "#94a3b8"
        elif not raw_path:
            text, color = "Choose a local GUI-control YOLO weights file to enable detection.", "#f59e0b"
        elif not Path(raw_path).expanduser().is_file():
            text, color = "The configured YOLO weights file was not found.", "#ef4444"
        else:
            try:
                runtime_ready = importlib.util.find_spec("ultralytics") is not None
            except (ImportError, ValueError):
                runtime_ready = False
            if runtime_ready:
                text, color = "YOLO visual control fallback is ready and runs locally.", "#10b981"
            else:
                text, color = "Weights found. Install Nikki with [vision-controls] to enable the runtime.", "#f59e0b"
        label.setText(text)
        label.setStyleSheet(f"color: {color}; font-size: 12px;")

    def _preview_coaching_overlay(self) -> None:
        self._publish_bus("coaching_overlay_show", id="hub-preview", kind="text",
                          x=80, y=96, text="Nikki overlay preview", duration_ms=3500,
                          text_color=self._overlay_text_color_input.text(),
                          bg_color=self._overlay_bg_color_input.text())

    def _reset_overlay_colors(self) -> None:
        for key, edit, default in (
            ("NIKKI_OVERLAY_TEXT_COLOR", self._overlay_text_color_input, "#FFFFFF"),
            ("NIKKI_OVERLAY_BG_COLOR", self._overlay_bg_color_input, "#0F172AD9"),
        ):
            previous = edit.blockSignals(True)
            edit.setText(default)
            edit.blockSignals(previous)
            self._on_overlay_color_committed(key, edit, default)

    def _publish_overlay_config(self) -> None:
        enabled = self._overlay_enabled_chk.isChecked() if hasattr(self, "_overlay_enabled_chk") else True
        fg = (
            self._overlay_text_color_input.text().strip()
            if hasattr(self, "_overlay_text_color_input")
            else "#FFFFFF"
        ) or "#FFFFFF"
        bg = (
            self._overlay_bg_color_input.text().strip()
            if hasattr(self, "_overlay_bg_color_input")
            else "#0F172AD9"
        ) or "#0F172AD9"
        self._publish_bus("coaching_overlay_config", enabled=enabled, text_color=fg, bg_color=bg)

    def _on_overlay_enabled_toggled(self, checked: bool) -> None:
        settings.save("NIKKI_OVERLAY_ENABLED", bool(checked))
        self._publish_overlay_config()

    def _on_overlay_color_text_changed(self, key: str, text: str) -> None:
        cleaned = text.strip()
        if _HEX_COLOR_RE.match(cleaned):
            settings.save(key, cleaned)
            self._publish_overlay_config()

    def _on_overlay_color_committed(self, key: str, edit: QLineEdit, default: str) -> None:
        cleaned = edit.text().strip()
        if not cleaned:
            cleaned = default
            edit.blockSignals(True)
            edit.setText(cleaned)
            edit.blockSignals(False)
        elif not _HEX_COLOR_RE.match(cleaned) and not QColor(cleaned).isValid():
            cleaned = _safe_get_str(key, default)
            edit.blockSignals(True)
            edit.setText(cleaned)
            edit.blockSignals(False)
        settings.save(key, cleaned)
        self._publish_overlay_config()

    def _pick_overlay_color(self, key: str, edit: QLineEdit, *, alpha: bool) -> None:
        cur = edit.text().strip() or ("#0F172AD9" if alpha else "#FFFFFF")
        initial = QColor(cur) if QColor(cur).isValid() else QColor("#FFFFFF")
        if alpha and len(cur) == 9 and cur.startswith("#"):
            try:
                initial = QColor(int(cur[1:3], 16), int(cur[3:5], 16), int(cur[5:7], 16), int(cur[7:9], 16))
            except ValueError:
                pass
        options = QColorDialog.ShowAlphaChannel if alpha else QColorDialog.ColorDialogOptions()
        chosen = QColorDialog.getColor(initial, self, "Select overlay color", options)
        if not chosen.isValid():
            return
        if alpha and chosen.alpha() < 255:
            hex_val = f"#{chosen.red():02X}{chosen.green():02X}{chosen.blue():02X}{chosen.alpha():02X}"
        else:
            hex_val = chosen.name().upper()
        edit.setText(hex_val)
        settings.save(key, hex_val)
        self._publish_overlay_config()

    def _on_hud_pinned_toggled(self, checked: bool) -> None:
        pinned = bool(checked)
        settings.save("NIKKI_HUD_PINNED", pinned)
        self._publish_bus("hud_pin_changed", pinned=pinned)
        try:
            from nikki.ui import ui_task_chip

            ui_task_chip.sync_pinned_hud(pinned)
        except Exception:
            pass

    def _on_external_mute_changed(self, _muted: bool = False) -> None:
        self._sync_switches()

    def _refresh_companion_status(self, status: str | None = None) -> None:
        if isinstance(status, str) and status:
            self._last_speech_status = status
        lbl = getattr(self, "_companion_mood_lbl", None)
        if lbl is None:
            return
        worker = getattr(self, "_worker", None)
        state = getattr(worker, "state", None) if worker is not None else None
        raw_mood = getattr(state, "mood", None) if state is not None else None
        mood = raw_mood if isinstance(raw_mood, str) and raw_mood else "content"
        raw_muted = getattr(state, "muted", False) if state is not None else False
        muted = raw_muted is True
        raw_status = getattr(self, "_last_speech_status", "idle")
        status_label = "Muted" if muted else {
            "idle": "Ready",
            "listening": "Listening…",
            "thinking": "Thinking…",
            "speaking": "Speaking…",
            "reacting": "Reacting",
        }.get(raw_status, "Ready")
        lbl.setText(f"Mood: {mood.capitalize()} · {status_label}")
        self._refresh_voice_status()

    def _on_toggle_silent_mode(self, enabled: bool) -> None:
        if bool(enabled) == tts.silent():
            return
        tts.set_silent(enabled)
        self._publish_bus("silent_mode_changed", on=bool(enabled))

    def _on_toggle_voice_interrupt(self, enabled: bool) -> None:
        self._persist_env_toggle("NIKKI_VOICE_INTERRUPT", enabled)
        tts.sync_voice_interrupt()
        self._refresh_voice_status()

    def _on_voice_interrupted_ui(self, source: str = "tap") -> None:
        if source == "voice":
            self._barge_in_until = time.monotonic() + 3.0
            QTimer.singleShot(3100, self._refresh_voice_status)
        self._refresh_voice_status()

    def _refresh_voice_status(self) -> None:
        lbl = getattr(self, "_voice_status_lbl", None)
        if lbl is None:
            return
        backend = {
            "kokoro": "Kokoro",
            "omnivoice": "OmniVoice",
            "light": "Windows voice",
        }.get(tts.voice_backend(), "Silent")
        mic_spec = os.getenv("NIKKI_MIC", "").strip()
        mic_label = mic_spec if mic_spec else "Default"
        if len(mic_label) > 24:
            mic_label = mic_label[:21].rstrip() + "…"
        barge_on = voice_interrupt.enabled()
        parts = [f"Voice: {backend}", f"Mic: {mic_label}", f"Barge-in: {'On' if barge_on else 'Off'}"]
        worker = getattr(self, "_worker", None)
        state = getattr(worker, "state", None) if worker is not None else None
        if state is not None and not isinstance(state, NonCallableMock):
            if bool(getattr(state, "meeting", None)):
                parts.append("Meeting quiet")
            elif getattr(state, "muted", False) is True:
                parts.append("Mic idle (muted)")
            elif getattr(getattr(state, "situation", None), "focus_state", None) == "deep":
                parts.append("Deep focus")
        if time.monotonic() < getattr(self, "_barge_in_until", 0.0):
            parts.append("Barge-in heard")
        lbl.setText(" · ".join(parts))

    def _on_bus_user_said(self, text: str = "", **_ignored) -> None:
        if self._pending_typed_echo and self._pending_typed_echo[0] == text:
            self._pending_typed_echo.pop(0)
            return
        self.message_received.emit("user", text)

    def _on_thread_state_changed(self, payload: object = None) -> None:
        self._refresh_pending_thread(payload if isinstance(payload, dict) else None)
        self._refresh_companion_continuity()

    @staticmethod
    def _format_pending_thread(kind: str, question: str, expects: str | None = None) -> str:
        if expects is None and kind:
            expects = threads.THREAD_KINDS.get(kind, ("free", 0))[0]
        prefix = {
            "yes_no": "Waiting for your reply (yes / no)",
            "done_or_later": "Waiting for your reply (done / later)",
            "place": "Waiting for a place",
        }.get(expects or "", "Waiting for your reply")
        return f"{prefix}: {question.strip()}"

    def _refresh_pending_thread(self, payload: dict | None = None) -> None:
        banner = getattr(self, "_pending_thread_banner", None)
        lbl = getattr(self, "_pending_thread_lbl", None)
        chat_input = getattr(self, "_chat_input", None)
        if banner is None or lbl is None:
            return
        if isinstance(payload, dict) and payload.get("event") == "opened":
            q = payload.get("question")
            if isinstance(q, str) and q.strip():
                kind = payload.get("thread") if isinstance(payload.get("thread"), str) else ""
                lbl.setText(self._format_pending_thread(kind, q))
                banner.setVisible(True)
                if chat_input is not None:
                    chat_input.setPlaceholderText("Answer Nikki's question…")
                return

        state = getattr(self._worker, "state", None) if self._worker is not None else None
        active = None
        if state is not None and not isinstance(state, NonCallableMock):
            store = getattr(state, "threads", None)
            if store is not None and not isinstance(store, NonCallableMock):
                active_fn = getattr(store, "active", None)
                if callable(active_fn):
                    active = active_fn()
        if (
            active is not None
            and isinstance(getattr(active, "question", None), str)
            and active.question.strip()
        ):
            kind = active.kind if isinstance(getattr(active, "kind", None), str) else ""
            expects = active.expects if isinstance(getattr(active, "expects", None), str) else None
            lbl.setText(self._format_pending_thread(kind, active.question, expects))
            banner.setVisible(True)
            if chat_input is not None:
                chat_input.setPlaceholderText("Answer Nikki's question…")
        else:
            lbl.setText("")
            banner.setVisible(False)
            if chat_input is not None:
                chat_input.setPlaceholderText("Message Nikki")

    def _refresh_companion_continuity(self) -> None:
        lbl = getattr(self, "_continuity_lbl", None)
        if lbl is None:
            return
        state = getattr(self._worker, "state", None) if self._worker is not None else None
        if state is None or isinstance(state, NonCallableMock):
            lbl.setText("")
            lbl.setVisible(False)
            return

        peek_fn = getattr(daily, "peek_first_chat_today", None)
        first_chat = bool(callable(peek_fn) and peek_fn(state) is True)

        y_note = ""
        digests = getattr(state, "digests", None)
        if digests is not None and not isinstance(digests, NonCallableMock) and callable(getattr(digests, "load", None)):
            yesterday = (datetime.now() - timedelta(days=1)).date()
            yd = digests.load(yesterday)
            if isinstance(yd, dict):
                if yd.get("tough_day") is True:
                    y_note = "Yesterday felt heavy — easy pace today"
                elif isinstance(yd.get("plan"), str) and yd["plan"].strip():
                    y_note = f"Yesterday's plan: {yd['plan'].strip()}"
                elif isinstance(yd.get("accomplishments"), list) and yd["accomplishments"] and isinstance(yd["accomplishments"][0], str):
                    y_note = f"Yesterday: {yd['accomplishments'][0]}"

        if first_chat and y_note:
            text = f"First chat today · {y_note}"
        elif y_note:
            text = y_note
        elif first_chat:
            text = "First chat today — ready when you are"
        else:
            text = ""

        lbl.setText(text)
        lbl.setVisible(bool(text))

    def _append_chat_message(self, role: str, text: str) -> None:
        if role != "user":
            self._last_spoken_text = text
        history = getattr(self, "_chat_history", None)
        if history is not None:
            history.add(role, str(text or ""))
        self._refresh_companion_continuity()

    def _toggle_avatar_visibility(self) -> None:
        if self._bubble is None:
            return
        is_visible = self._bubble.isVisible()
        new_visible = not is_visible
        self._bubble.set_avatar_visible(new_visible)
        info_lbl = getattr(self, "_avatar_info_lbl", None)
        if new_visible:
            self._avatar_toggle_btn.setText("Hide Nikki")
            if info_lbl is not None:
                info_lbl.setText("Nikki is on your desktop")
                info_lbl.setStyleSheet("font-weight: 700; color: #10b981;")
        else:
            self._avatar_toggle_btn.setText("Show Nikki")
            if info_lbl is not None:
                info_lbl.setText("Nikki is hidden (only this window)")
                info_lbl.setStyleSheet("font-weight: 700; color: #f59e0b;")

    def _trigger_voice_talk(self) -> None:
        if self._worker is not None:
            self._worker.submit_tap()

    def _find_bubble(self):
        if self._bubble is not None:
            return self._bubble
        from PySide6.QtWidgets import QApplication
        from nikki.ui.bubble import Bubble
        for w in QApplication.topLevelWidgets():
            if isinstance(w, Bubble):
                self._bubble = w
                if self._worker is None:
                    self._worker = getattr(w, "worker", None)
                return w
        return None

    def _send_user_message(self, text: str) -> None:
        if not text.strip() or self._worker is None:
            return
        self._pending_typed_echo.append(text)
        if len(self._pending_typed_echo) > 16:
            del self._pending_typed_echo[:-16]
        self._append_chat_message("user", text)
        self._worker.submit_typed(text)

    def _on_send_chat(self) -> None:
        text = self._chat_input.text().strip()
        if text:
            self._chat_input.clear()
            self._send_user_message(text)

    def _on_toggle_mute(self, checked: bool) -> None:
        if self._worker:
            st = self._worker.state
            st.muted = checked
            st.focus_until = None
            if not checked:
                st.muted_by_meeting = False
                if self._bubble is not None:
                    self._bubble._muted_by_pose = False
            bus = getattr(self._worker, "bus", None)
            if bus is not None:
                bus.publish("mute_changed", muted=checked)
        if self._bubble is not None and hasattr(self._bubble, "_refresh_menu"):
            self._bubble._refresh_menu()
        self._refresh_companion_status()

    def _on_toggle_conv_mode(self, checked: bool) -> None:
        setter = getattr(self._bubble, "set_conversation_mode", None) if self._bubble is not None else None
        if callable(setter):
            setter(checked)
            return
        if self._worker:
            self._worker.conversation_mode = checked
        settings.save("NIKKI_CONVERSATION_MODE", checked)

    def _get_user_controls(self):
        worker = getattr(self, "_worker", None)
        state = getattr(worker, "state", None) if worker is not None else None
        controls = getattr(state, "user_controls", None) if state is not None else None
        if (
            controls is not None
            and not isinstance(controls, NonCallableMock)
            and callable(getattr(controls, "apply_preset", None))
        ):
            return controls
        cached = getattr(self, "_fallback_user_controls", None)
        if cached is None:
            from nikki.interaction.user_controls import UserControls

            cached = UserControls()
            self._fallback_user_controls = cached
        return cached

    def _on_behavior_preset_changed(self, _index: int) -> None:
        preset = self._behavior_preset_combo.currentData()
        if preset:
            self._get_user_controls().apply_preset(str(preset))

    def _sync_switches(self) -> None:
        pairs = [
            (getattr(self, "_presence_chk", None), settings.get_bool("NIKKI_PRESENCE_SCAN")),
            (getattr(self, "_proactive_chk", None), settings.get_bool("NIKKI_PROACTIVE_VISION")),
            (getattr(self, "_proactive_vision_chk", None), settings.get_bool("NIKKI_PROACTIVE_VISION")),
            (getattr(self, "_tray_close_chk", None), settings.get_bool("NIKKI_CLOSE_TO_TRAY")),
            (getattr(self, "_silent_mode_chk", None), settings.get_bool("NIKKI_SILENT_MODE")),
            (getattr(self, "_voice_interrupt_chk", None), settings.get_bool("NIKKI_VOICE_INTERRUPT")),
            (getattr(self, "_thinking_sounds_chk", None), settings.get_bool("NIKKI_THINKING_SOUNDS")),
            (getattr(self, "_app_awareness_chk", None), settings.get_bool("NIKKI_APP_AWARENESS")),
            (getattr(self, "_passive_memory_chk", None), settings.get_bool("NIKKI_PASSIVE_MEMORY")),
            (getattr(self, "_duck_listening_chk", None), settings.get_bool("NIKKI_DUCK_WHILE_LISTENING")),
            (getattr(self, "_overlay_enabled_chk", None), _safe_get_bool("NIKKI_OVERLAY_ENABLED", True)),
            (getattr(self, "_yolo_controls_chk", None), _safe_get_bool("NIKKI_YOLO_CONTROLS", False)),
            (getattr(self, "_double_esc_kill_chk", None), _safe_get_bool("NIKKI_DOUBLE_ESC_KILL", True)),
            (getattr(self, "_stream_clauses_chk", None), _safe_get_bool("NIKKI_STREAM_CLAUSES", True)),
            (getattr(self, "_hud_pinned_chk", None), _safe_get_bool("NIKKI_HUD_PINNED", False)),
        ]
        speed_combo = getattr(self, "_agent_cursor_speed_combo", None)
        if speed_combo is not None:
            cur_speed = _safe_get_str("NIKKI_AGENT_CURSOR_SPEED", "normal").lower()
            s_idx = speed_combo.findData(cur_speed)
            if s_idx >= 0 and speed_combo.currentIndex() != s_idx:
                speed_combo.blockSignals(True)
                speed_combo.setCurrentIndex(s_idx)
                speed_combo.blockSignals(False)
        for edit_attr, key, default in (
            ("_overlay_text_color_input", "NIKKI_OVERLAY_TEXT_COLOR", "#FFFFFF"),
            ("_overlay_bg_color_input", "NIKKI_OVERLAY_BG_COLOR", "#0F172AD9"),
            ("_yolo_model_input", "NIKKI_YOLO_MODEL", ""),
        ):
            edit = getattr(self, edit_attr, None)
            if edit is not None:
                val = _safe_get_str(key, default)
                if edit.text().strip() != val:
                    edit.blockSignals(True)
                    edit.setText(val)
                    edit.blockSignals(False)
        self._update_yolo_status()
        preset_combo = getattr(self, "_behavior_preset_combo", None)
        if preset_combo is not None:
            preset_name = self._get_user_controls().current_preset()
            if preset_name:
                idx = preset_combo.findData(preset_name)
                if idx >= 0 and preset_combo.currentIndex() != idx:
                    preset_combo.blockSignals(True)
                    preset_combo.setCurrentIndex(idx)
                    preset_combo.blockSignals(False)
        if self._worker is not None:
            st = self._worker.state
            pairs.append((getattr(self, "_mute_chk", None), bool(getattr(st, "muted", False))))
            pairs.append((getattr(self, "_conv_mode_chk", None), bool(getattr(self._worker, "conversation_mode", True))))
            if hasattr(st, "gestures"):
                pairs.append((getattr(self, "_gesture_chk", None), bool(getattr(st.gestures, "running", False))))
        for box, on in pairs:
            if box is not None and box.isChecked() != on:
                box.blockSignals(True)
                box.setChecked(on)
                box.blockSignals(False)
        self._sync_stt_widgets()
        self._refresh_companion_status()
        self._refresh_voice_status()
        self._refresh_companion_continuity()
        self._refresh_pending_thread()

    def _sync_stt_widgets(self) -> None:
        backend = settings.get_str("NIKKI_STT_BACKEND").lower()
        combo = getattr(self, "_stt_backend_combo", None)
        if combo is not None:
            combo.blockSignals(True)
            combo.setCurrentIndex(1 if backend == "google" else 0)
            combo.blockSignals(False)
        mode = getattr(self, "_stt_mode_combo", None)
        if mode is not None:
            from nikki.ui import ui_hub_brain

            mode.blockSignals(True)
            mode.setCurrentIndex(ui_hub_brain.stt_mode_index())
            mode.blockSignals(False)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_switches()

    def _refresh_mic_devices(self) -> None:
        combo = getattr(self, "_mic_combo", None)
        if combo is None:
            return
        current = os.getenv("NIKKI_MIC", "").strip()
        combo.blockSignals(True)
        combo.clear()
        combo.addItem("Windows default microphone", -1)
        for idx, name in stt.list_microphones():
            combo.addItem(name, idx)
        match = combo.findText(current) if current else 0
        combo.setCurrentIndex(max(match, 0))
        combo.blockSignals(False)

    def _on_mic_device_changed(self, index: int) -> None:
        dev_idx = self._mic_combo.currentData()
        stt.set_microphone_device(dev_idx if dev_idx != -1 else None)
        self._persist_env_value("NIKKI_MIC", self._mic_combo.currentText() if dev_idx not in (None, -1) else "")
        voice_interrupt.invalidate_calibration()
        if hasattr(self, "_tab_level_meter") and self._tab_level_meter and self._tab_level_meter.is_running:
            target_dev = dev_idx if dev_idx is not None and dev_idx != -1 else None
            self._tab_level_meter.stop()
            self._tab_level_meter.start(device=target_dev)
        self._refresh_voice_status()

    def _start_mic_monitoring(self) -> None:
        if not hasattr(self, "_tab_level_meter") or self._tab_level_meter is None:
            from nikki.perception.audio_level import LevelMeter
            self._tab_level_meter = LevelMeter()
        dev_idx = self._mic_combo.currentData() if hasattr(self, "_mic_combo") else None
        target_dev = dev_idx if dev_idx is not None and dev_idx != -1 else None
        self._tab_level_meter.start(device=target_dev)
        self._mic_level_timer.start(50)

    def _stop_mic_monitoring(self) -> None:
        if hasattr(self, "_tab_level_meter") and self._tab_level_meter is not None:
            self._tab_level_meter.stop()
        self._mic_level_timer.stop()
        meter = getattr(self, "_mic_meter", None)
        if meter is not None:
            meter.setValue(0)

    def _on_tab_changed(self, index: int) -> None:
        if index == 3:
            self._sync_switches()
        if index == 1:
            self._start_mic_monitoring()
            self._scan_cameras_once()
        else:
            test_btn = getattr(self, "_test_mic_btn", None)
            if test_btn is None or test_btn.isEnabled():
                self._stop_mic_monitoring()
        if index == 2:
            self._check_all_model_statuses()
            if not os.environ.get("PYTEST_CURRENT_TEST"):
                self._check_ollama_status_bg()

    def _on_stt_backend_changed(self, index: int) -> None:
        settings.save("NIKKI_STT_BACKEND", "whisper" if index == 0 else "google")
        stt.reload_config()
        self._sync_stt_widgets()

    def _poll_mic_level(self) -> None:
        meter = getattr(self, "_mic_meter", None)
        if meter is None:
            return
        level = 0.0
        if hasattr(self, "_tab_level_meter") and self._tab_level_meter is not None and self._tab_level_meter.is_running:
            level = self._tab_level_meter.level
        elif self._worker and hasattr(self._worker, "level_meter") and self._worker.level_meter is not None:
            level = getattr(self._worker.level_meter, "level", 0.0)
        meter.setValue(min(int(level * 100), 100))

    def _on_test_microphone(self) -> None:
        self._test_mic_btn.setEnabled(False)
        self._test_mic_result.setText("Listening for 3 seconds. Say something…")
        self._test_mic_result.setStyleSheet("color: #3b82f6; font-size: 12px; font-weight: bold;")
        self._start_mic_monitoring()

        def run_test():
            try:
                text = stt.listen(phrase_time_limit=3.0, timeout=3.0)
                status = getattr(stt, "last_status", "unknown")
                if text:
                    res = f"✓ Success! Heard: \"{text}\""
                elif status == "silence":
                    res = "No speech detected (silent). Microphone is connected and working."
                elif status == "blocked":
                    res = "❌ Windows is blocking the microphone. Settings tab → Windows privacy → Open settings."
                elif status == "denied":
                    res = "❌ The microphone is switched off in Nikki's permissions (Settings tab)."
                elif status == "no_mic":
                    res = "❌ Error: Could not open microphone. Check device permissions."
                else:
                    res = f"Microphone active (status: {status})."
            except Exception as exc:
                res = f"❌ Mic test error: {exc}"
            self.mic_test_finished.emit(res)

        threading.Thread(target=run_test, daemon=True).start()

    def _on_mic_test_done(self, message: str) -> None:
        self._test_mic_result.setText(message)
        if message.startswith("✓") or "connected and working" in message:
            self._test_mic_result.setStyleSheet("color: #10b981; font-weight: 600; font-size: 12px;")
        elif message.startswith("❌"):
            self._test_mic_result.setStyleSheet("color: #ef4444; font-weight: 600; font-size: 12px;")
        else:
            self._test_mic_result.setStyleSheet("color: #f59e0b; font-weight: 600; font-size: 12px;")
        self._test_mic_btn.setEnabled(True)
        if hasattr(self, "tabs") and self.tabs.currentIndex() != 1:
            self._stop_mic_monitoring()

    def _refresh_camera_devices(self) -> None:
        combo = getattr(self, "_cam_combo", None)
        if combo is None:
            return
        if os.environ.get("PYTEST_CURRENT_TEST"):
            self._fill_camera_devices(camera.list_available_cameras())
            return
        combo.blockSignals(True)
        combo.clear()
        combo.addItem("Looking for cameras…", None)
        combo.blockSignals(False)

        def run() -> None:
            try:
                found = camera.list_available_cameras()
            except Exception:
                found = []
            self.cameras_found.emit(found)

        threading.Thread(target=run, name="hub-cameras", daemon=True).start()

    def _fill_camera_devices(self, cams: list) -> None:
        combo = getattr(self, "_cam_combo", None)
        if combo is None:
            return
        combo.blockSignals(True)
        combo.clear()
        if not cams:
            combo.addItem("No camera found", 0)
        else:
            for c in cams:
                combo.addItem(f"{c['name']} [{c['backend']}]", c["index"])
        saved = combo.findData(settings.get_int("NIKKI_CAMERA_INDEX") or 0)
        combo.setCurrentIndex(max(saved, 0))
        combo.blockSignals(False)

    def _on_camera_device_changed(self, index: int) -> None:
        idx = self._cam_combo.currentData()
        if idx is not None:
            settings.save("NIKKI_CAMERA_INDEX", str(idx))
            camera.use(index=int(idx))

    def _on_camera_backend_changed(self, text: str) -> None:
        backend = text.split()[0].lower()
        settings.save("NIKKI_CAMERA_BACKEND", backend)
        camera.use(backend=backend)

    def _toggle_camera_preview(self) -> None:
        if self._cam_preview_running:
            self._stop_camera_preview()
        else:
            self._start_camera_preview()

    def _start_camera_preview(self) -> None:
        if not permissions.is_granted("camera_access"):
            QMessageBox.information(
                self,
                "Camera Permission Required",
                "Camera & Vision Access is currently disabled. Enable it in Settings & Security below to preview your camera.",
            )
            return
        from nikki.core import packs

        if not packs.installed("camera"):
            from nikki.ui import ui_packs

            ui_packs.offer(self, "camera", self._start_camera_preview)
            return
        cam_idx = self._cam_combo.currentData() or 0
        b_text = self._cam_backend_combo.currentText()
        backend = b_text.split()[0].lower()
        self._cam_capture = camera.open_camera(target_index=cam_idx, backend=backend)
        if self._cam_capture is None or not self._cam_capture.isOpened():
            QMessageBox.warning(
                self,
                "Camera Access",
                f"Could not open Camera index {cam_idx}.\n\n"
                "Please verify that your webcam is connected and not in use by another app.",
            )
            return
        self._cam_preview_running = True
        from nikki.ui.ui_hub_devices import set_preview_running

        set_preview_running(self._cam_preview_btn, True)
        self._cam_timer.start(33)

    def _stop_camera_preview(self) -> None:
        self._cam_timer.stop()
        if self._cam_capture is not None:
            try:
                self._cam_capture.release()
            except Exception:
                pass
            self._cam_capture = None
        self._cam_preview_running = False
        btn = getattr(self, "_cam_preview_btn", None)
        if btn is not None:
            from nikki.ui.ui_hub_devices import set_preview_running

            set_preview_running(btn, False)
        preview = getattr(self, "_cam_preview", None)
        if preview is not None:
            preview.reset_view("Camera preview is off.")

    def _fetch_camera_frame(self) -> None:
        if self._cam_capture is None or not self._cam_capture.isOpened():
            return
        ok, frame = self._cam_capture.read()
        if ok and frame is not None:
            self.frame_ready.emit(frame)

    def _on_toggle_gesture_control(self, checked: bool) -> None:
        if self._bubble:
            if checked:
                self._bubble.worker.state.gestures.start()
                tts.say("Gesture control on.")
            else:
                self._bubble.worker.state.gestures.stop()
                tts.say("Gesture control off.")

    def _on_toggle_presence(self, checked: bool) -> None:
        settings.save("NIKKI_PRESENCE_SCAN", checked)
        setter = getattr(self._bubble, "set_presence_scan", None) if self._bubble is not None else None
        if callable(setter):
            setter(checked)

    def _on_toggle_proactive_vision(self, checked: bool) -> None:
        settings.save("NIKKI_PROACTIVE_VISION", checked)
        self._sync_switches()

    def _check_ollama_status_bg(self) -> None:
        def _check():
            running = ollama_manager.is_running()
            installed = ollama_manager.is_installed()
            models = []
            if running:
                models = ollama_manager.list_models()
                msg = f"Ollama is Running · {len(models)} model{'s' if len(models) != 1 else ''} installed"
            elif installed:
                msg = "Ollama is Installed but stopped"
            else:
                msg = "Ollama is not installed on this PC"
            self.ollama_status_checked.emit(running, msg, models)

        threading.Thread(target=_check, daemon=True).start()

    def _on_ollama_status_updated(self, running: bool, msg: str, models: list) -> None:
        if hasattr(self, "_ollama_status_lbl"):
            self._ollama_status_lbl.setText(msg)
            if running:
                self._ollama_status_lbl.setStyleSheet("color: #10b981;")
                self._start_ollama_btn.setText("Running")
                self._start_ollama_btn.setEnabled(False)
                self._start_ollama_btn.setVisible(True)
                self._download_ollama_site_btn.setVisible(False)
            elif "Installed" in msg:
                self._ollama_status_lbl.setStyleSheet("color: #f59e0b;")
                self._start_ollama_btn.setText("Start Ollama")
                self._start_ollama_btn.setEnabled(True)
                self._start_ollama_btn.setVisible(True)
                self._download_ollama_site_btn.setVisible(False)
            else:
                self._ollama_status_lbl.setStyleSheet("")
                self._start_ollama_btn.setVisible(False)
                self._download_ollama_site_btn.setVisible(True)

    def _on_start_ollama_clicked(self) -> None:
        self._start_ollama_btn.setEnabled(False)
        self._start_ollama_btn.setText("Starting...")
        self._ollama_status_lbl.setText("Starting Ollama…")
        self._ollama_status_lbl.setStyleSheet("color: #3b82f6;")

        def _do_start():
            ok, msg = ollama_manager.start_ollama()
            self.ollama_service_started.emit(ok, msg)

        threading.Thread(target=_do_start, daemon=True).start()

    def _on_ollama_service_started(self, ok: bool, msg: str) -> None:
        self._start_ollama_btn.setEnabled(True)
        if ok:
            QMessageBox.information(self, "Ollama Started", f"Ollama is now running!\n\n{msg}")
            self._check_ollama_status_bg()
            self._check_all_model_statuses()
        else:
            QMessageBox.warning(self, "Ollama Error", f"Could not start Ollama:\n\n{msg}")
            self._start_ollama_btn.setText("Try again")

    def _on_quick_download_model(self, model_tag: str) -> None:
        for attr in ("_btn_dl_smol", "_btn_dl_llama", "_btn_dl_qwen", "_btn_dl_deepseek"):
            btn = getattr(self, attr, None)
            if btn is not None:
                btn.setEnabled(False)
        progress = getattr(self, "_ollama_dl_progress", None)
        if progress is not None:
            progress.setVisible(True)
            progress.setValue(5)
        status_lbl = getattr(self, "_ollama_dl_status_lbl", None)
        if status_lbl is not None:
            status_lbl.setVisible(True)
            status_lbl.setText(f"Connecting to Ollama to download '{model_tag}'...")

        def _do_pull():
            def _cb(pct, status_text):
                self.ollama_pull_progress.emit(pct, status_text)

            if not ollama_manager.is_running():
                ok, msg = ollama_manager.start_ollama()
                if not ok:
                    self.ollama_pull_finished.emit(False, f"{model_tag}: Ollama isn't running ({msg})")
                    return
            ok, msg = ollama_manager.pull_model(model_tag, progress_cb=_cb)
            self.ollama_pull_finished.emit(ok, f"{model_tag}: {msg}")

        threading.Thread(target=_do_pull, daemon=True).start()

    def _on_ollama_pull_progress(self, pct: int, status_text: str) -> None:
        progress = getattr(self, "_ollama_dl_progress", None)
        if progress is not None:
            progress.setValue(pct)
        status_lbl = getattr(self, "_ollama_dl_status_lbl", None)
        if status_lbl is not None:
            status_lbl.setText(status_text)

    def _on_ollama_pull_finished(self, ok: bool, msg: str) -> None:
        for attr in ("_btn_dl_smol", "_btn_dl_llama", "_btn_dl_qwen", "_btn_dl_deepseek"):
            btn = getattr(self, attr, None)
            if btn is not None:
                btn.setEnabled(True)
        progress = getattr(self, "_ollama_dl_progress", None)
        if progress is not None:
            progress.setVisible(False)
        status_lbl = getattr(self, "_ollama_dl_status_lbl", None)
        if status_lbl is not None:
            status_lbl.setVisible(False)

        if ok:
            tag = msg.split(": ", 1)[0].strip()
            model_input = getattr(self, "_llm_model_input", None)
            if model_input is not None:
                model_input.setText(tag)
                self._on_save_llm_config()
            QMessageBox.information(
                self,
                "Model Ready",
                f"Model '{tag}' has been downloaded successfully and configured as Nikki's AI Brain!\n\n"
                "Nikki will now think and talk using this local model.",
            )
            self._check_ollama_status_bg()
            self._check_all_model_statuses()
        else:
            QMessageBox.warning(self, "Download Failed", f"Could not download model:\n\n{msg}")

    def _check_all_model_statuses(self) -> None:
        if os.environ.get("PYTEST_CURRENT_TEST"):
            self._apply_model_statuses(self._probe_model_statuses())
            return

        def run() -> None:
            try:
                self.model_statuses_probed.emit(self._probe_model_statuses())
            except Exception:
                logging.getLogger(__name__).exception("model status probe failed")

        threading.Thread(target=run, name="hub-model-status", daemon=True).start()

    @staticmethod
    def _probe_model_statuses() -> dict:
        found: dict = {}
        try:
            from nikki.interaction import tts as tts_mod
            found["voice"] = (tts_mod.voice_available(), tts_mod.voice_backend())
        except Exception:
            found["voice"] = None
        try:
            from nikki.mind import embed_model
            found["embed"] = embed_model._snapshot() is not None
        except Exception:
            found["embed"] = None
        try:
            import huggingface_hub
            stt_cached = (
                huggingface_hub.try_to_load_from_cache(f"Systran/faster-whisper-{config.STT_MODEL}", "model.bin")
                or huggingface_hub.try_to_load_from_cache("Systran/faster-whisper-small.en", "model.bin")
                or huggingface_hub.try_to_load_from_cache("Systran/faster-whisper-tiny.en", "model.bin")
            )
            found["stt"] = stt.ready() or stt_cached is not None
        except Exception:
            found["stt"] = None
        from nikki.ai import llm, local_brain
        found["local_brain"] = local_brain.ready()
        found["ollama"] = ollama_manager.is_running()
        found["llm"] = llm.available()
        return found

    def _apply_model_statuses(self, found: dict) -> None:
        self._last_model_statuses = dict(found)
        voice = found.get("voice")
        label_map = {"kokoro": "natural voice", "omnivoice": "studio voice", "light": "basic Windows voice"}
        tts_lbl = getattr(self, "_tts_status_lbl", None)
        if tts_lbl is not None:
            if voice is None:
                tts_lbl.setText("Not downloaded / Offline fallback")
            elif voice[0] and voice[1] in label_map:
                tts_lbl.setText(f"✓ Voice ready ({label_map[voice[1]]})")
                tts_lbl.setStyleSheet("color: #10b981; font-weight: 600;")
            else:
                tts_lbl.setText("Voice weights not downloaded (Windows fallback active)")
                tts_lbl.setStyleSheet("color: #f59e0b; font-weight: 600;")

        embed = found.get("embed")
        embed_lbl = getattr(self, "_embed_status_lbl", None)
        embed_btn = getattr(self, "_embed_download_btn", None)
        if embed_lbl is not None:
            if embed is None:
                embed_lbl.setText("Offline hashed recall active")
            elif embed:
                embed_lbl.setText("✓ Memory ready")
                embed_lbl.setStyleSheet("color: #10b981; font-weight: 600;")
                if embed_btn is not None:
                    embed_btn.setText("✓ Installed")
            else:
                embed_lbl.setText("Not downloaded yet (optional, ~87 MB)")
                embed_lbl.setStyleSheet("color: #f59e0b; font-weight: 600;")
                if embed_btn is not None:
                    embed_btn.setText("📥 Download memory model (~87 MB)")

        stt_ready = found.get("stt")
        stt_lbl = getattr(self, "_stt_status_lbl", None)
        if stt_lbl is not None:
            if stt_ready is None:
                stt_lbl.setText("Offline")
            elif stt_ready:
                stt_lbl.setText("✓ Speech recognition ready")
                stt_lbl.setStyleSheet("color: #10b981; font-weight: 600;")
            else:
                stt_lbl.setText("Model downloading or uninitialized")
                stt_lbl.setStyleSheet("color: #f59e0b; font-weight: 600;")

        local_lbl = getattr(self, "_local_brain_status_lbl", None)
        local_btn = getattr(self, "_toggle_local_brain_btn", None)
        if local_lbl is not None:
            if found.get("local_brain"):
                local_lbl.setText("✓ Built-in brain is running")
                local_lbl.setStyleSheet("color: #10b981; font-weight: 600;")
                if local_btn is not None:
                    local_btn.setText("Stop built-in brain")
            else:
                local_lbl.setText("Built-in brain: off")
                local_lbl.setStyleSheet("color: #64748b;")
                if local_btn is not None:
                    local_btn.setText("Start built-in brain")

        cur_url = os.getenv("NIKKI_LLM_BASE_URL", "")
        cur_model = os.getenv("NIKKI_LLM_MODEL", "")
        brain_lbl = getattr(self, "_brain_status_lbl", None)
        overview_lbl = getattr(self, "_hub_overview_lbl", None)
        header_pill = getattr(self, "_header_brain_pill", None)

        if found.get("ollama") and ("11434" in cur_url or not cur_url):
            if brain_lbl is not None:
                brain_lbl.setText(f"AI brain: Local Ollama ({cur_model or 'Connected'})")
                brain_lbl.setStyleSheet("color: #10b981;")
            if overview_lbl is not None:
                overview_lbl.setText(f"Connected to Ollama on this PC ({cur_model or 'llama3.2'}). Fully private.")
                overview_lbl.setStyleSheet("color: #10b981;")
            if header_pill is not None:
                header_pill.setText(f"Local: {cur_model or 'llama3.2'}")
                self._style_brain_pill("QPushButton { background: #064e3b; color: #6ee7b7; font-size: 11px; font-weight: 700; padding: 2px 10px; border-radius: 12px; border: 1px solid #10b981; }")
        elif found.get("local_brain"):
            if brain_lbl is not None:
                brain_lbl.setText("AI brain: built-in brain")
                brain_lbl.setStyleSheet("color: #10b981;")
            if overview_lbl is not None:
                overview_lbl.setText("Using the built-in brain on this PC. Fully private.")
                overview_lbl.setStyleSheet("color: #10b981;")
            if header_pill is not None:
                header_pill.setText("Built-in brain")
                self._style_brain_pill("QPushButton { background: #064e3b; color: #6ee7b7; font-size: 11px; font-weight: 700; padding: 2px 10px; border-radius: 12px; border: 1px solid #10b981; }")
        elif found.get("llm"):
            if brain_lbl is not None:
                brain_lbl.setText("AI brain: cloud API")
                brain_lbl.setStyleSheet("color: #38bdf8;")
            if overview_lbl is not None:
                overview_lbl.setText("Using a cloud AI with your API key.")
                overview_lbl.setStyleSheet("color: #38bdf8;")
            if header_pill is not None:
                header_pill.setText("Cloud API")
                self._style_brain_pill("QPushButton { background: #0c4a6e; color: #7dd3fc; font-size: 11px; font-weight: 700; padding: 2px 10px; border-radius: 12px; border: 1px solid #0284c7; }")
        else:
            if brain_lbl is not None:
                brain_lbl.setText("AI brain: off. Set one up on the AI Brain page.")
                brain_lbl.setStyleSheet("color: #f59e0b;")
            if overview_lbl is not None:
                overview_lbl.setText("No AI brain connected: basic mode. Commands work, free chat doesn't. Start Ollama or add an API key below.")
                overview_lbl.setStyleSheet("color: #f59e0b;")
            if header_pill is not None:
                header_pill.setText("Basic mode")
                self._style_brain_pill("QPushButton { background: #451a03; color: #fcd34d; font-size: 11px; font-weight: 700; padding: 2px 10px; border-radius: 12px; border: 1px solid #f59e0b; }")

    def _style_brain_pill(self, css: str) -> None:
        from nikki.ui.ui_material import remap_css

        self._header_brain_pill.setStyleSheet(remap_css(css))

    def _on_download_tts(self) -> None:
        from nikki.core.model_downloader import _tts_spec
        self._tts_download_btn.setEnabled(False)
        self._tts_progress.setVisible(True)
        self._tts_progress.setValue(10)
        if tts.voice_backend() == "light":
            self._tts_status_lbl.setText("Configuring built-in Windows voice...")
        else:
            spec = _tts_spec()
            self._tts_status_lbl.setText(f"Downloading {spec.name} (~{spec.size_mb} MB)...")
        self._tts_status_lbl.setStyleSheet("color: #3b82f6; font-weight: 600;")

        def run_dl():
            from nikki.core.model_downloader import _default_download_tts
            try:
                _default_download_tts(lambda p, msg: self.tts_progress_updated.emit(p, msg))
                self.tts_finished.emit(True, "Voice synthesis ready!")
            except Exception as exc:
                self.tts_finished.emit(False, str(exc))

        threading.Thread(target=run_dl, daemon=True).start()

    def _update_tts_progress(self, pct: int, msg: str) -> None:
        self._tts_progress.setValue(pct)
        self._tts_status_lbl.setText(msg)

    def _on_tts_done(self, ok: bool, msg: str) -> None:
        self._tts_progress.setVisible(False)
        self._tts_download_btn.setEnabled(True)
        if ok:
            self._tts_status_lbl.setText("✓ " + msg)
            self._tts_status_lbl.setStyleSheet("color: #10b981; font-weight: 600;")
        else:
            self._tts_status_lbl.setText("❌ " + msg)
            self._tts_status_lbl.setStyleSheet("color: #ef4444; font-weight: 600;")
        self._check_all_model_statuses()

    def _on_test_voice(self) -> None:
        tts.say(f"Hello {config.owner_name()}! My voice is connected and working beautifully.")

    def _on_download_stt(self) -> None:
        self._stt_download_btn.setEnabled(False)
        self._stt_progress.setVisible(True)
        self._stt_progress.setValue(15)
        self._stt_status_lbl.setText("Downloading the speech model… (one time only)")
        self._stt_status_lbl.setStyleSheet("color: #3b82f6; font-weight: 600;")

        def run_dl():
            from nikki.core.model_downloader import _default_download_stt
            try:
                _default_download_stt(lambda p, msg: self.stt_progress_updated.emit(p, msg))
                self.stt_finished.emit(True, f"Speech recognition ({config.STT_MODEL}) ready!")
            except Exception as exc:
                self.stt_finished.emit(False, str(exc))

        threading.Thread(target=run_dl, daemon=True).start()

    def _update_stt_progress(self, pct: int, msg: str) -> None:
        self._stt_progress.setValue(pct)
        self._stt_status_lbl.setText(msg)

    def _on_stt_done(self, ok: bool, msg: str) -> None:
        self._stt_progress.setVisible(False)
        self._stt_download_btn.setEnabled(True)
        if ok:
            self._stt_status_lbl.setText("✓ " + msg)
            self._stt_status_lbl.setStyleSheet("color: #10b981; font-weight: 600;")
        else:
            self._stt_status_lbl.setText("❌ " + msg)
            self._stt_status_lbl.setStyleSheet("color: #ef4444; font-weight: 600;")
        self._check_all_model_statuses()

    def _on_llm_provider_changed(self, index: int) -> None:
        if index == 0:
            self._llm_url_input.setText("http://127.0.0.1:11434/v1")
            cur = self._llm_model_input.text().strip()
            if not cur or "gemini" in cur:
                self._llm_model_input.setText("llama3.2:3b")
            self._api_key_input.setText("ollama")
            self._llm_feedback_lbl.setText("Ollama runs on this PC, so nothing leaves it. Press Start Ollama if it is stopped.")
            self._llm_feedback_lbl.setStyleSheet("color: #3b82f6; font-size: 12px;")
            self._ollama_card.setVisible(True)
            self._get_key_btn.setVisible(False)
        elif index == 1:
            self._llm_url_input.setText("http://127.0.0.1:1234/v1")
            cur = self._llm_model_input.text().strip()
            if not cur or "gemini" in cur:
                self._llm_model_input.setText("local-model")
            self._api_key_input.setText("lm-studio")
            self._llm_feedback_lbl.setText("In LM Studio, start its local server, then press Test.")
            self._llm_feedback_lbl.setStyleSheet("color: #3b82f6; font-size: 12px;")
            self._ollama_card.setVisible(False)
            self._get_key_btn.setVisible(False)
        elif index == 2:
            self._llm_url_input.setText("https://generativelanguage.googleapis.com/v1beta/openai")
            self._llm_model_input.setText("gemini-2.5-flash")
            saved_key = keystore.get_secret("NIKKI_LLM_API_KEY") or ""
            self._api_key_input.setText(saved_key if saved_key not in ("ollama", "lm-studio", "local") else "")
            self._llm_feedback_lbl.setText("Press \"Get a free key\", paste the key, then press Test and Save.")
            self._llm_feedback_lbl.setStyleSheet("color: #3b82f6; font-size: 12px;")
            self._ollama_card.setVisible(False)
            self._get_key_btn.setVisible(True)
        elif index == 3:
            self._llm_feedback_lbl.setText("Enter the server address, model name and key from your AI provider.")
            self._llm_feedback_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
            self._ollama_card.setVisible(False)
            self._get_key_btn.setVisible(False)
        elif index == 4:
            self._llm_url_input.setText("http://127.0.0.1:9379/v1")
            self._llm_model_input.setText("gemma4-e2b")
            self._api_key_input.setText("local")
            self._llm_backend_combo.setCurrentIndex(1)
            self._llm_feedback_lbl.setText("Experimental brain built into Nikki. Press Start on the Built-in brain row.")
            self._llm_feedback_lbl.setStyleSheet("color: #3b82f6; font-size: 12px;")
            self._ollama_card.setVisible(False)
            self._get_key_btn.setVisible(False)
            return
        if self._llm_backend_combo.currentData() == "local":
            self._llm_backend_combo.setCurrentIndex(0)

    def _on_fetch_local_models(self) -> None:
        url = self._llm_url_input.text().strip()
        self._llm_feedback_lbl.setText("Scanning for installed models...")
        self._llm_feedback_lbl.setStyleSheet("color: #3b82f6; font-size: 12px;")

        def _do_fetch():
            models = []
            try:
                import requests
                clean_host = url.replace("/v1", "").rstrip("/")
                try:
                    r = requests.get(f"{clean_host}/api/tags", timeout=2.5)
                    if r.status_code == 200:
                        data = r.json()
                        models = [m["name"] for m in data.get("models", [])]
                except Exception:
                    pass

                if not models:
                    key = self._api_key_input.text().strip() or "none"
                    r = requests.get(f"{url.rstrip('/')}/models", headers={"Authorization": f"Bearer {key}"}, timeout=2.5)
                    if r.status_code == 200:
                        data = r.json()
                        items = data.get("data", [])
                        models = [m.get("id", "") for m in items if m.get("id")]

                if models:
                    self.llm_models_fetched.emit(True, models, "")
                else:
                    self.llm_models_fetched.emit(True, [], "No models returned. Make sure Ollama/LM Studio is running and a model is loaded.")
            except Exception as exc:
                self.llm_models_fetched.emit(False, [], str(exc))

        threading.Thread(target=_do_fetch, daemon=True).start()

    def _on_llm_models_fetched(self, ok: bool, models: list, err: str) -> None:
        if ok and models:
            menu = QMenu(self)
            for m in models:
                action = menu.addAction(m)
                action.triggered.connect(lambda _=False, name=m: self._llm_model_input.setText(name))
            menu.exec(self._detect_models_btn.mapToGlobal(QPoint(0, self._detect_models_btn.height())))
            self._llm_feedback_lbl.setText(f"✓ Found {len(models)} installed models: {', '.join(models[:3])}")
            self._llm_feedback_lbl.setStyleSheet("color: #10b981; font-weight: bold; font-size: 12px;")
        elif ok:
            self._llm_feedback_lbl.setText(err or "No models found.")
            self._llm_feedback_lbl.setStyleSheet("color: #f59e0b; font-size: 12px;")
        else:
            self._llm_feedback_lbl.setText(f"Fetch failed: {err}")
            self._llm_feedback_lbl.setStyleSheet("color: #ef4444; font-size: 12px;")

    def _on_test_llm_connection(self) -> None:
        url = self._llm_url_input.text().strip()
        model = self._llm_model_input.text().strip()
        key = self._api_key_input.text().strip()
        self._llm_feedback_lbl.setText("Testing connection...")
        self._llm_feedback_lbl.setStyleSheet("color: #3b82f6; font-size: 12px;")

        def _do_test():
            try:
                import requests
                clean_host = url.replace("/v1", "").rstrip("/")
                ok = False
                msg = ""
                try:
                    r = requests.get(f"{clean_host}/api/tags", timeout=3.0)
                    if r.status_code == 200:
                        ok = True
                        data = r.json()
                        available_models = [m.get("name") for m in data.get("models", [])]
                        if model in available_models:
                            msg = f"✓ Connected to local Ollama server! Model '{model}' is installed and active."
                        else:
                            msg = f"✓ Connected to local Ollama server! (Available models: {', '.join(available_models[:3]) or 'none yet'})"
                except Exception:
                    pass

                if not ok:
                    headers = {"Authorization": f"Bearer {key}"} if key else {}
                    r = requests.get(f"{url.rstrip('/')}/models", headers=headers, timeout=3.0)
                    if r.status_code == 200:
                        ok = True
                        msg = "✓ Connected! The AI brain answered."
                    else:
                        msg = f"HTTP {r.status_code}: {r.text[:80]}"

                self.llm_test_finished.emit(ok, msg, f"Model: {model} at {url}")
            except Exception as exc:
                self.llm_test_finished.emit(False, f"Connection refused: {exc}", f"{url}")

        threading.Thread(target=_do_test, daemon=True).start()

    def _on_llm_test_done(self, ok: bool, msg: str, details: str) -> None:
        if ok:
            self._llm_feedback_lbl.setText(msg)
            self._llm_feedback_lbl.setStyleSheet("color: #10b981; font-weight: bold; font-size: 12px;")
            QMessageBox.information(self, "Connection Successful", f"Successfully connected to AI Brain!\n\nDetails: {details}\n\n{msg}")
            self._check_all_model_statuses()
        else:
            self._llm_feedback_lbl.setText(f"❌ {msg}")
            self._llm_feedback_lbl.setStyleSheet("color: #ef4444; font-weight: bold; font-size: 12px;")
            QMessageBox.warning(self, "Connection Failed", f"Could not connect to AI Brain:\n\n{details}\n{msg}\n\nTip: If using Ollama, ensure it is started and has a model downloaded.")

    def _persist_env_toggle(self, key: str, enabled: bool) -> None:
        settings.save(key, bool(enabled))

    def _on_download_embed_model(self) -> None:
        self._embed_download_btn.setEnabled(False)
        self._embed_status_lbl.setText("Downloading semantic model (~87 MB)...")
        self._embed_status_lbl.setStyleSheet("color: #3b82f6; font-weight: 600;")

        def run_fetch() -> None:
            try:
                from nikki.mind import embed_model
                embed_model.fetch()
                self.embed_finished.emit(True, "Semantic Recall Model ready (all-MiniLM-L6-v2)!")
            except Exception as exc:
                self.embed_finished.emit(False, str(exc))

        threading.Thread(target=run_fetch, daemon=True).start()

    def _on_embed_done(self, ok: bool, msg: str) -> None:
        self._check_all_model_statuses()
        self._embed_download_btn.setEnabled(True)
        if ok:
            self._embed_status_lbl.setText("✓ " + msg)
            self._embed_status_lbl.setStyleSheet("color: #10b981; font-weight: 600;")
            if not self._embed_recall_chk.isChecked():
                self._embed_recall_chk.setChecked(True)
        else:
            self._embed_status_lbl.setText(f"❌ {msg}")
            self._embed_status_lbl.setStyleSheet("color: #ef4444; font-weight: 600;")

    def _on_save_llm_config(self) -> None:
        url = self._llm_url_input.text().strip()
        model = self._llm_model_input.text().strip()
        key = self._api_key_input.text().strip()
        prov_idx = self._llm_provider_combo.currentIndex()
        backend = self._llm_backend_combo.currentData() or ("local" if prov_idx == 4 else "cloud")
        resp_len = self._response_length_combo.currentData() or "short"

        if url:
            os.environ["NIKKI_LLM_BASE_URL"] = url
        if model:
            os.environ["NIKKI_LLM_MODEL"] = model
        os.environ["NIKKI_LLM_BACKEND"] = backend
        os.environ["NIKKI_RESPONSE_LENGTH"] = resp_len
        key_stored = True
        if key:
            os.environ["NIKKI_LLM_API_KEY"] = key
            key_stored = keystore.set_secret("NIKKI_LLM_API_KEY", key)

        try:
            from nikki.core.env_file import update_env
            updates = {
                "NIKKI_LLM_BASE_URL": url,
                "NIKKI_LLM_MODEL": model,
                "NIKKI_LLM_BACKEND": backend,
                "NIKKI_RESPONSE_LENGTH": resp_len,
            }
            if not key_stored:
                updates["NIKKI_LLM_API_KEY"] = key
            update_env(keystore.ENV_PATH, updates)
        except Exception:
            pass

        self._llm_feedback_lbl.setText("✓ Configuration saved and applied!")
        self._llm_feedback_lbl.setStyleSheet("color: #10b981; font-weight: bold; font-size: 12px;")
        self._check_all_model_statuses()
        QMessageBox.information(
            self,
            "Brain saved",
            f"Saved! Nikki will use this brain from now on.\n\n"
            f"• Brain: {self._llm_provider_combo.currentText()}\n"
            f"• Model: {model}\n"
            f"• Reply length: {resp_len}",
        )

    def _on_toggle_local_brain(self) -> None:
        from nikki.ai import local_brain
        if local_brain.ready():
            local_brain.stop()
            self._local_brain_status_lbl.setText("Built-in brain: off")
            self._local_brain_status_lbl.setStyleSheet("color: #64748b;")
            self._toggle_local_brain_btn.setText("Start built-in brain")
        else:
            self._local_brain_status_lbl.setText("Starting the built-in brain…")
            local_brain.start_in_background()
            QTimer.singleShot(3000, self._check_all_model_statuses)

    def _on_run_bootstrapper(self) -> None:
        self._deps_progress.setVisible(True)
        self._deps_progress.setValue(10)
        self._deps_status_lbl.setText("Downloading and installing AI components...")

        def run_boot():
            try:
                from scripts import bootstrap_dependencies
                bootstrap_dependencies.bootstrap(progress_cb=lambda pct, msg="": self.deps_progress_updated.emit(f"{pct}% - {msg}" if isinstance(pct, int) else str(pct)))
                self.deps_finished.emit(True, "")
            except Exception as exc:
                self.deps_finished.emit(False, str(exc))

        threading.Thread(target=run_boot, daemon=True).start()

    def _update_deps_progress(self, msg: str) -> None:
        self._deps_status_lbl.setText(msg)
        if "%" in msg:
            try:
                pct = int(msg.split("%")[0].strip())
                self._deps_progress.setValue(pct)
            except Exception:
                pass

    def _on_bootstrapper_done(self, ok: bool, err: str = "") -> None:
        self._deps_progress.setVisible(False)
        if ok:
            self._deps_status_lbl.setText("✓ All AI packages installed successfully!")
            self._deps_status_lbl.setStyleSheet("color: #10b981; font-weight: 600;")
            self._check_all_model_statuses()
        else:
            self._deps_status_lbl.setText(f"❌ Installation failed: {err}")
            self._deps_status_lbl.setStyleSheet("color: #ef4444; font-weight: 600;")

    def _on_save_profile(self) -> None:
        name = self._user_name_input.text().strip()
        city = self._city_input.text().strip()
        worker = getattr(self, "_worker", None)
        state = getattr(worker, "state", None) if worker is not None else None
        sem_mem = getattr(state, "semantic_memory", None) if state is not None else None
        if name:
            settings.save("NIKKI_OWNER_NAME", name)
            if sem_mem is not None and hasattr(sem_mem, "remember"):
                try:
                    sem_mem.remember("name", name, source="profile", confidence=1.0)
                except Exception:
                    pass
        if city:
            settings.save("NIKKI_HOME_LOCATION", city)
            if sem_mem is not None and hasattr(sem_mem, "remember"):
                try:
                    sem_mem.remember("lives_in", city, source="profile", confidence=1.0)
                except Exception:
                    pass
        self._refresh_lookup_status()
        self._refresh_companion_continuity()
        QMessageBox.information(self, "Profile Saved", f"Profile updated for {name} ({city}).")

    def _on_open_logs(self) -> None:
        log_dir = str(config.DATA_DIR)
        if sys.platform == "win32":
            os.startfile(log_dir)
        else:
            subprocess.Popen(["xdg-open", log_dir])

    def _on_permission_toggled(self, key: str, value: bool, switch) -> None:
        from nikki.core import permissions as perms_mod

        try:
            perms_mod.set_permission(key, bool(value))
        except OSError as exc:
            actual = perms_mod.is_granted(key)
            with QSignalBlocker(switch):
                switch.setChecked(actual)
            self._refresh_lookup_status()
            QMessageBox.warning(
                self,
                "Couldn't save permission",
                f"Nikki could not save that permission change ({type(exc).__name__}). "
                "Existing saved permissions were kept; any turn-off remains active for this session.",
            )

    def _on_open_permissions_dialog(self) -> None:
        from nikki.ui.ui_permissions_dialog import WindowsPermissionsDialog
        dlg = WindowsPermissionsDialog(parent=self)
        if dlg.exec():
            self._refresh_permissions()

    def _refresh_permissions(self) -> None:
        chks = getattr(self, "_perm_chks", None)
        if not chks:
            return
        current = permissions.get_all_permissions()
        for key, chk in chks.items():
            with QSignalBlocker(chk):
                chk.setChecked(current.get(key, False))
        self._refresh_lookup_status()

    def _refresh_lookup_status(self) -> None:
        row = getattr(self, "_lookup_row", None)
        if row is None:
            return
        if not permissions.lookup_allowed():
            status = "Off. Weather is unavailable until you turn on online lookups."
        elif not config.home_location().strip():
            status = "On. For automatic weather, save Your city above. You can also ask for a specific city."
        else:
            status = "On. Weather can use your saved city."
        row.sub.setText(status + " " + permissions.PERMISSION_METADATA["network_lookup"]["description"])

    def _refresh_device_lists(self) -> None:
        self._refresh_mic_devices()
        self._refresh_speaker_devices()
        self._camera_scan_pending = True
        if self.tabs.currentIndex() == 1:
            self._scan_cameras_once()

    def _scan_cameras_once(self) -> None:
        if getattr(self, "_camera_scan_pending", False) and getattr(self, "_cam_combo", None) is not None:
            self._camera_scan_pending = False
            self._refresh_camera_devices()

    def _on_quit_app(self) -> None:
        """Trigger complete exit of Nikki."""
        from nikki.core import supervisor

        supervisor.note_quit()
        if hasattr(self, "_companion") and self._companion:
            self._companion.request_quit()
        else:
            QApplication.quit()

    def closeEvent(self, event) -> None:
        if self._cam_preview_running:
            self._stop_camera_preview()
        self._cam_timer.stop()
        self._stop_mic_monitoring()
        if os.environ.get("PYTEST_CURRENT_TEST"):
            self._disconnect_worker_bus()
            if NikkiAppWindow._instance is self:
                NikkiAppWindow._instance = None
            event.accept()
            return
        tray_chk = getattr(self, "_tray_close_chk", None)
        close_to_tray = tray_chk.isChecked() if tray_chk is not None else settings.get_bool("NIKKI_CLOSE_TO_TRAY")
        if close_to_tray:
            event.ignore()
            self.hide()
        else:
            self._disconnect_worker_bus()
            event.accept()
            self._on_quit_app()
