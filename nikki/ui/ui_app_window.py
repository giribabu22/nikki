"""Nikki App Layer: The primary desktop application control center and companion hub.

Provides a full desktop application layer to configure basic functionalities,
control microphone and camera devices with live test previews, toggle desktop
avatar visibility (hide/show), manage AI models (STT, TTS, LLMs), run 1-click
system diagnostics and auto-fixes, and download external voice and model libraries
directly within the app with no technical knowledge required.
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading

import cv2
import numpy as np
from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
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

from nikki.ai import ollama_manager
from nikki.core import config, keystore, permissions, resources, settings, windows_privacy
from nikki.interaction import stt, tts
from nikki.perception import camera
from nikki.ui import theme, ui_hub_help, ui_hub_shell, ui_onboarding, ui_polish


class _CameraPreviewWidget(QLabel):
    """Widget displaying live camera frames with proper aspect ratio."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(320, 240)
        self.setStyleSheet(
            "background-color: #090d16; border: 2px dashed #334155; border-radius: 10px; color: #94a3b8; font-size: 13px;"
        )
        self.setText("📷 Camera Preview Offline\nClick '▶ Start Camera Preview' below to test.")

    def update_frame(self, frame_bgr: np.ndarray) -> None:
        if frame_bgr is None or frame_bgr.size == 0:
            return
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        bytes_per_line = ch * w
        qimg = QImage(rgb.data, w, h, bytes_per_line, QImage.Format_RGB888)
        pixmap = QPixmap.fromImage(qimg)
        scaled = pixmap.scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.setPixmap(scaled)

    def reset_view(self, message: str = "Camera Preview Stopped") -> None:
        self.clear()
        self.setText(message)


class SystemDoctorDialog(QDialog):
    """Comprehensive diagnostic scanner and 1-click auto-fixer for all Nikki services."""

    scan_finished = Signal(dict)
    fix_finished = Signal(bool, str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("🩺 Fix Problems")
        self.resize(560, 700)
        self.setMinimumSize(520, 640)
        self.setMinimumSize(480, 480)
        self.setStyleSheet(
            "QDialog { background-color: #0b0f19; color: #f8fafc; font-family: 'Segoe UI', system-ui, sans-serif; }"
            "QFrame { background-color: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 12px; }"
            "QLabel { color: #f8fafc; }"
            "QPushButton { background-color: #334155; color: white; border: 1px solid #475569; border-radius: 8px; padding: 8px 16px; font-weight: 600; }"
            "QPushButton:hover { background-color: #475569; border-color: #818cf8; }"
        )
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(18, 18, 18, 18)

        header = QHBoxLayout()
        icon = QLabel("🩺")
        icon.setStyleSheet("font-size: 28px;")
        header.addWidget(icon)

        title_col = QVBoxLayout()
        title = QLabel("Fix Problems")
        title.setStyleSheet("font-size: 16px; font-weight: 800; color: #a5b4fc;")
        subtitle = QLabel("Checks your microphone, voice, AI brain and camera, and fixes what it can.")
        subtitle.setStyleSheet("font-size: 12px; color: #94a3b8;")
        title_col.addWidget(title)
        title_col.addWidget(subtitle)
        header.addLayout(title_col, 1)
        layout.addLayout(header)

        self._cards_layout = QVBoxLayout()
        self._cards_layout.setSpacing(8)

        self._items = {
            "mic": self._create_status_row("🎙️ Microphone", "Checking…"),
            "voice": self._create_status_row("🗣️ Nikki's voice", "Checking…"),
            "stt": self._create_status_row("👂 Understanding your speech", "Checking…"),
            "brain": self._create_status_row("🧠 AI brain", "Checking…"),
            "cam": self._create_status_row("📷 Camera", "Checking…"),
            "mcp": self._create_status_row("⚡ PC tools", "Checking…"),
            "pc": self._create_status_row("💻 PC memory", "Checking…"),
        }
        for row in self._items.values():
            self._cards_layout.addWidget(row["frame"])
        layout.addLayout(self._cards_layout)

        self._progress = QProgressBar()
        self._progress.setVisible(False)
        self._progress.setFixedHeight(12)
        layout.addWidget(self._progress)

        self._status_summary = QLabel("Press \"Check everything\" to start.")
        self._status_summary.setStyleSheet("color: #94a3b8; font-size: 12px; font-weight: 600;")
        layout.addWidget(self._status_summary)

        btn_box = QHBoxLayout()
        self._scan_btn = QPushButton("🔍 Check everything")
        self._scan_btn.clicked.connect(self.run_diagnostics)
        btn_box.addWidget(self._scan_btn)

        self._auto_fix_btn = QPushButton("⚡ Fix automatically")
        self._auto_fix_btn.setStyleSheet("background-color: #10b981; color: white; font-weight: bold;")
        self._auto_fix_btn.clicked.connect(self.run_auto_fix)
        btn_box.addWidget(self._auto_fix_btn)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        btn_box.addWidget(close_btn)
        layout.addLayout(btn_box)
        ui_polish.polish(self)

        self.scan_finished.connect(self._on_scan_finished)
        self.fix_finished.connect(self._on_fix_finished)

        QTimer.singleShot(200, self.run_diagnostics)

    def _create_status_row(self, title: str, initial_text: str) -> dict:
        frame = QFrame()
        frame.setStyleSheet("background-color: #1e293b; border: 1px solid #334155; border-radius: 8px; padding: 10px;")
        l = QHBoxLayout(frame)
        l.setContentsMargins(10, 6, 10, 6)

        lbl_t = QLabel(title)
        lbl_t.setStyleSheet("font-weight: 700; font-size: 12px; color: #f8fafc;")
        l.addWidget(lbl_t)
        l.addStretch()

        lbl_s = QLabel(initial_text)
        lbl_s.setStyleSheet("font-size: 11px; font-weight: 600; color: #94a3b8;")
        l.addWidget(lbl_s)
        return {"frame": frame, "title": lbl_t, "status": lbl_s}

    def run_diagnostics(self) -> None:
        self._scan_btn.setEnabled(False)
        self._status_summary.setText("Checking… this takes a few seconds.")
        self._status_summary.setStyleSheet("color: #3b82f6; font-size: 12px;")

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
                lbl.setText(("✓ " if ok else "⚠️ ") + text)
                lbl.setStyleSheet("font-size: 11px; font-weight: 700; color: " + ("#10b981;" if ok else "#f59e0b;"))
                if not ok:
                    issues_count += 1

        if issues_count == 0:
            self._status_summary.setText("🎉 Everything looks good (all green).")
            self._status_summary.setStyleSheet("color: #10b981; font-weight: bold; font-size: 12px;")
            self._auto_fix_btn.setEnabled(False)
        else:
            self._status_summary.setText(f"Found {issues_count} problem(s). Press \"Fix automatically\" to try fixing them.")
            self._status_summary.setStyleSheet("color: #f59e0b; font-weight: bold; font-size: 12px;")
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
        self._status_summary.setText(f"✓ Done: {msg}")
        self._status_summary.setStyleSheet("color: #10b981; font-weight: bold; font-size: 12px;")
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

    _instance: NikkiAppWindow | None = None

    @classmethod
    def get_instance(cls, bubble=None, worker=None) -> NikkiAppWindow:
        if cls._instance is None:
            cls._instance = NikkiAppWindow(bubble=bubble, worker=worker)
        elif bubble is not None:
            cls._instance._bubble = bubble
            cls._instance._worker = worker
        return cls._instance

    def __init__(self, bubble=None, worker=None, parent=None) -> None:
        super().__init__(parent)
        NikkiAppWindow._instance = self
        self._bubble = bubble
        self._worker = worker or (bubble.worker if bubble else None)

        self.setWindowTitle("Nikki Hub")
        self.resize(980, 740)
        self.setMinimumSize(860, 620)

        self._cam_timer = QTimer(self)
        self._cam_timer.timeout.connect(self._fetch_camera_frame)
        self._cam_capture: cv2.VideoCapture | None = None
        self._cam_preview_running = False

        self._mic_level_timer = QTimer(self)
        self._mic_level_timer.timeout.connect(self._poll_mic_level)
        self._mic_test_thread: threading.Thread | None = None
        self._tab_level_meter = None

        self._last_spoken_text = ""
        self.model_statuses_probed.connect(self._apply_model_statuses)
        self.cameras_found.connect(self._fill_camera_devices)

        self._setup_ui()
        self._connect_signals()
        self._refresh_device_lists()
        self._sync_states_from_companion()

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

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_lbl = QLabel("✨ Nikki Hub")
        title_lbl.setStyleSheet("font-size: 21px; font-weight: 800; color: #c4b5fd; letter-spacing: 0.5px;")

        status_sub_row = QHBoxLayout()
        status_sub_row.setSpacing(8)
        self._status_badge = QLabel("● Ready")
        self._status_badge.setStyleSheet("color: #10b981; font-weight: 700; font-size: 12px;")
        status_sub_row.addWidget(self._status_badge)

        self._header_brain_pill = QPushButton("🧠 Checking Brain...")
        self._header_brain_pill.setStyleSheet(
            "QPushButton { background: #1e293b; color: #94a3b8; font-size: 11px; font-weight: 700; padding: 2px 10px; border-radius: 12px; border: 1px solid #334155; }"
            "QPushButton:hover { border-color: #818cf8; color: white; }"
        )
        self._header_brain_pill.setToolTip("Click to jump to AI Brain configuration")
        self._header_brain_pill.clicked.connect(lambda: self.tabs.setCurrentIndex(2))
        status_sub_row.addWidget(self._header_brain_pill)
        status_sub_row.addStretch()

        title_col.addWidget(title_lbl)
        title_col.addLayout(status_sub_row)
        header.addLayout(title_col)

        header.addStretch()

        self._doctor_btn = QPushButton("🩺 Fix Problems")
        self._doctor_btn.setStyleSheet(
            "QPushButton { background-color: #1e293b; color: #38bdf8; font-weight: 700; padding: 8px 14px; border-radius: 8px; border: 1px solid #0284c7; }"
            "QPushButton:hover { background-color: #0369a1; color: white; }"
        )
        self._doctor_btn.setToolTip("Run 1-click comprehensive scan and auto-fix all connection & voice issues")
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
        self.tabs.addTab(self._build_assistant_tab(pal), "💬 Chat")
        self.tabs.addTab(self._scrolled(self._build_devices_tab(pal)), "🎛️ Devices")
        self.tabs.addTab(self._build_models_tab(pal), "🧠 AI Brain")
        self.tabs.addTab(self._scrolled(self._build_settings_tab(pal)), "⚙️ Settings")
        self.tabs.addTab(ui_hub_shell.LazyPage(lambda: ui_hub_help.build(self), tighten=True), "Help")
        root_layout.addWidget(self.tabs)
        ui_hub_shell.apply_shell(self)
        self._polish_widgets()

    def _polish_widgets(self) -> None:
        ui_polish.polish(self)

    def _persist_env_value(self, key: str, value: str) -> None:
        os.environ[key] = value
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return
        try:
            from nikki.core.env_file import update_env
            update_env(keystore.ENV_PATH, {key: value})
        except Exception:
            pass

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
        for device, (lbl, fix_btn) in self._win_privacy_rows.items():
            state = windows_privacy.status(device)
            ok = state in (windows_privacy.ALLOWED, windows_privacy.UNKNOWN)
            lbl.setText(windows_privacy.explain(device, state))
            lbl.setStyleSheet("color: #10b981; font-size: 12px;" if ok else "color: #f59e0b; font-weight: 600; font-size: 12px;")
            fix_btn.setVisible(not ok)

    def _refresh_speaker_devices(self) -> None:
        current = os.getenv("NIKKI_SPEAKER", "").strip()
        self._speaker_combo.blockSignals(True)
        self._speaker_combo.clear()
        self._speaker_combo.addItem("Windows default speaker", "")
        for _index, name in tts.list_speakers():
            self._speaker_combo.addItem(name, name)
        self._speaker_combo.setCurrentIndex(max(self._speaker_combo.findData(current), 0))
        self._speaker_combo.blockSignals(False)

    def _on_speaker_changed(self, _index: int) -> None:
        name = self._speaker_combo.currentData() or ""
        tts.set_output_device(name or None)
        self._persist_env_value("NIKKI_SPEAKER", name)

    def _open_system_doctor(self) -> None:
        dlg = SystemDoctorDialog(self)
        dlg.exec()
        self._check_all_model_statuses()

    def _build_assistant_tab(self, pal: theme.Palette) -> QWidget:
        from nikki.ui import ui_hub_chat

        return ui_hub_chat.build(self)

    def _repeat_last_reply(self) -> None:
        if self._last_spoken_text:
            tts.say(self._last_spoken_text)
        else:
            tts.say("Hello! I'm Nikki, ready whenever you are.")

    def _build_devices_tab(self, pal: theme.Palette) -> QWidget:
        tab = QWidget()
        layout = QHBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(16)

        mic_grp = QGroupBox("🎙️ Microphone and Speaker")
        mic_layout = QVBoxLayout(mic_grp)
        mic_layout.setSpacing(12)

        mic_layout.addWidget(QLabel("Microphone you talk into:"))
        self._mic_combo = QComboBox()
        self._mic_combo.currentIndexChanged.connect(self._on_mic_device_changed)
        mic_layout.addWidget(self._mic_combo)

        mic_layout.addWidget(QLabel("Speech recognition:"))
        self._stt_backend_combo = QComboBox()
        self._stt_backend_combo.addItems(["On this PC (private, works offline)", "Google online (needs internet)"])
        self._stt_backend_combo.currentIndexChanged.connect(self._on_stt_backend_changed)
        mic_layout.addWidget(self._stt_backend_combo)

        mic_layout.addWidget(QLabel("Sound level (moves when you talk):"))
        self._mic_meter = QProgressBar()
        self._mic_meter.setRange(0, 100)
        self._mic_meter.setValue(0)
        self._mic_meter.setFixedHeight(20)
        self._mic_meter.setStyleSheet(
            "QProgressBar { border: 1px solid #334155; border-radius: 10px; text-align: center; background: #0b0f19; font-weight: bold; color: white; }"
            "QProgressBar::chunk { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #10b981, stop:0.7 #3b82f6, stop:1 #ec4899); border-radius: 9px; }"
        )
        mic_layout.addWidget(self._mic_meter)

        test_mic_box = QHBoxLayout()
        self._test_mic_btn = QPushButton("🎤 Test microphone (speak for 3 seconds)")
        self._test_mic_btn.setStyleSheet("font-weight: bold; background-color: #3b82f6; color: white;")
        self._test_mic_btn.clicked.connect(self._on_test_microphone)
        test_mic_box.addWidget(self._test_mic_btn)
        mic_layout.addLayout(test_mic_box)

        self._test_mic_result = QLabel("Press Test and say something.")
        self._test_mic_result.setStyleSheet("color: #94a3b8; font-size: 12px;")
        self._test_mic_result.setWordWrap(True)
        mic_layout.addWidget(self._test_mic_result)

        refresh_mics_btn = QPushButton("🔄 Refresh devices")
        refresh_mics_btn.clicked.connect(self._refresh_mic_devices)
        mic_layout.addWidget(refresh_mics_btn)

        speaker_title = QLabel("🔊 Speaker (where Nikki's voice plays):")
        speaker_title.setStyleSheet("font-weight: 700; color: #a5b4fc; margin-top: 10px;")
        mic_layout.addWidget(speaker_title)
        self._speaker_combo = QComboBox()
        self._speaker_combo.currentIndexChanged.connect(self._on_speaker_changed)
        mic_layout.addWidget(self._speaker_combo)
        test_speaker_btn = QPushButton("▶ Play test voice")
        test_speaker_btn.clicked.connect(self._on_test_voice)
        mic_layout.addWidget(test_speaker_btn)

        mic_layout.addStretch()
        layout.addWidget(mic_grp, 1)

        cam_grp = QGroupBox("📷 Camera (optional)")
        cam_layout = QVBoxLayout(cam_grp)
        cam_layout.setSpacing(12)

        cam_sel_row = QHBoxLayout()
        cam_sel_row.addWidget(QLabel("Camera:"))
        self._cam_combo = QComboBox()
        self._cam_combo.currentIndexChanged.connect(self._on_camera_device_changed)
        cam_sel_row.addWidget(self._cam_combo, 1)
        cam_layout.addLayout(cam_sel_row)

        cam_backend_row = QHBoxLayout()
        cam_backend_row.addWidget(QLabel("Driver (advanced):"))
        self._cam_backend_combo = QComboBox()
        self._cam_backend_combo.addItems(["dshow (DirectShow - Standard)", "msmf (Media Foundation)", "any (Auto)"])
        self._cam_backend_combo.currentTextChanged.connect(self._on_camera_backend_changed)
        cam_backend_row.addWidget(self._cam_backend_combo, 1)
        cam_layout.addLayout(cam_backend_row)

        self._cam_preview = _CameraPreviewWidget()
        cam_layout.addWidget(self._cam_preview)

        preview_btns = QHBoxLayout()
        self._cam_preview_btn = QPushButton("▶ Start Camera Preview")
        self._cam_preview_btn.setStyleSheet("font-weight: bold; background-color: #6366f1; color: white;")
        self._cam_preview_btn.clicked.connect(self._toggle_camera_preview)
        preview_btns.addWidget(self._cam_preview_btn)

        rescan_cam_btn = QPushButton("🔄 Re-scan Cameras")
        rescan_cam_btn.clicked.connect(self._refresh_camera_devices)
        preview_btns.addWidget(rescan_cam_btn)
        cam_layout.addLayout(preview_btns)

        self._gesture_chk = QCheckBox("Control Nikki with head and hand gestures")
        self._gesture_chk.toggled.connect(self._on_toggle_gesture_control)
        cam_layout.addWidget(self._gesture_chk)

        self._presence_chk = QCheckBox("Say hi when I sit down at my PC")
        self._presence_chk.toggled.connect(self._on_toggle_presence)
        cam_layout.addWidget(self._presence_chk)

        self._proactive_chk = QCheckBox("Watch my screen for errors and offer help")
        self._proactive_chk.toggled.connect(self._on_toggle_proactive_vision)
        cam_layout.addWidget(self._proactive_chk)

        cam_layout.addStretch()
        layout.addWidget(cam_grp, 1)

        return tab

    def _build_models_tab(self, pal: theme.Palette) -> QWidget:
        from nikki.ui import ui_hub_brain

        return ui_hub_brain.build(self)

    _PERMISSION_ICONS = {
        "win_control": ("window", "blue"), "browser_tabs": ("tasks", "teal"), "browser_agent": ("tasks", "orange"),
        "personal_info": ("lock", "purple"), "mic_access": ("mic", "green"), "camera_access": ("camera", "orange"),
        "screen_inspection": ("screen", "pink"),
    }

    def _build_settings_tab(self, pal: theme.Palette) -> QWidget:
        from nikki.ui.ui_rows import LinkRow, Row, SwitchGroup, SwitchRow, group, section

        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(6)

        grp_profile = QGroupBox("About you")
        prof_layout = QGridLayout(grp_profile)
        prof_layout.setSpacing(10)

        prof_layout.addWidget(QLabel("What should Nikki call you?"), 0, 0)
        self._user_name_input = QLineEdit()
        self._user_name_input.setText(config.OWNER_NAME)
        prof_layout.addWidget(self._user_name_input, 0, 1)

        prof_layout.addWidget(QLabel("Your city (for weather):"), 1, 0)
        self._city_input = QLineEdit()
        self._city_input.setPlaceholderText("e.g., Seattle, London, Tokyo")
        self._city_input.setText(os.getenv("NIKKI_HOME_LOCATION", ""))
        prof_layout.addWidget(self._city_input, 1, 1)

        save_prof_btn = QPushButton("Save")
        save_prof_btn.setProperty("variant", "primary")
        save_prof_btn.clicked.connect(self._on_save_profile)
        prof_layout.addWidget(save_prof_btn, 2, 1, Qt.AlignRight)

        layout.addWidget(grp_profile)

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
            row.switch.toggled.connect(lambda val, k=p_key: perms_mod.set_permission(k, val))
            self._perm_chks[p_key] = row.switch
            perm_rows.append(row)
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
        })

        self._tray_close_chk = QCheckBox("Closing this window keeps Nikki running in the background")
        self._tray_close_chk.setChecked(True)
        app_layout.addWidget(self._tray_close_chk)

        self._proactive_vision_chk = QCheckBox("Let Nikki comment on my screen without being asked")
        self._proactive_vision_chk.setChecked(os.getenv("NIKKI_PROACTIVE_VISION", "false").strip().lower() == "true")
        self._proactive_vision_chk.toggled.connect(lambda val: self._persist_env_toggle("NIKKI_PROACTIVE_VISION", val))
        app_layout.addWidget(self._proactive_vision_chk)

        self._voice_interrupt_chk = QCheckBox("Let me interrupt Nikki by talking (works best with a headset)")
        self._voice_interrupt_chk.setChecked(settings.get_bool("NIKKI_VOICE_INTERRUPT"))
        self._voice_interrupt_chk.toggled.connect(lambda val: self._persist_env_toggle("NIKKI_VOICE_INTERRUPT", val))
        app_layout.addWidget(self._voice_interrupt_chk)

        open_logs = LinkRow("folder", "orange", "Open logs and data folder", "", trailing="open")
        open_logs.clicked.connect(self._on_open_logs)
        app_layout.addWidget(open_logs)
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
        self._refresh_device_lists()
        self._check_all_model_statuses()

    def _execute_guide_prompt(self, prompt: str) -> None:
        self.tabs.setCurrentIndex(0)
        self._send_user_message(prompt)

    def _connect_signals(self) -> None:
        self.frame_ready.connect(self._cam_preview.update_frame)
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

        if hasattr(self, "tabs"):
            self.tabs.currentChanged.connect(self._on_tab_changed)

        if self._worker is not None and hasattr(self._worker, "bus"):
            self._worker.bus.subscribe("state_changed", lambda status, **_: self.speech_status_changed.emit(status))
            self._worker.bus.subscribe("user_said", lambda text, **_: self.message_received.emit("user", text))
            self._worker.bus.subscribe("nikki_said", lambda text, **_: self.message_received.emit("nikki", text))

    def _sync_states_from_companion(self) -> None:
        if self._worker is not None:
            st = self._worker.state
            self._mute_chk.setChecked(getattr(st, "muted", False))
            self._conv_mode_chk.setChecked(getattr(self._worker, "conversation_mode", True))

            if hasattr(st, "gestures"):
                self._gesture_chk.setChecked(st.gestures.running)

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

        self._llm_provider_combo.blockSignals(True)
        self._llm_provider_combo.setCurrentIndex(prov_idx)
        self._llm_provider_combo.blockSignals(False)
        self._ollama_card.setVisible(prov_idx == 0)
        self._get_key_btn.setVisible(prov_idx == 2)

        if prov_idx == 2:
            self._llm_url_input.setText(current_url or "https://generativelanguage.googleapis.com/v1beta/openai")
            self._llm_model_input.setText(current_model or "gemini-2.5-flash")
        elif prov_idx == 4:
            self._llm_url_input.setText(current_url or "http://127.0.0.1:9379/v1")
            self._llm_model_input.setText(current_model or "gemma4-e2b")
        elif prov_idx == 1:
            self._llm_url_input.setText(current_url or "http://127.0.0.1:1234/v1")
            self._llm_model_input.setText(current_model or "local-model")
        else:
            self._llm_url_input.setText(current_url or "http://127.0.0.1:11434/v1")
            self._llm_model_input.setText(current_model or "llama3.2:3b")

        if current_key:
            self._api_key_input.setText(current_key)

        b_idx = self._llm_backend_combo.findData(current_backend)
        self._llm_backend_combo.setCurrentIndex(b_idx if b_idx >= 0 else 0)
        cur_len = os.getenv("NIKKI_RESPONSE_LENGTH", "short").strip().lower()
        r_idx = self._response_length_combo.findData(cur_len)
        self._response_length_combo.setCurrentIndex(r_idx if r_idx >= 0 else 0)

        self._embed_recall_chk.blockSignals(True)
        self._embed_recall_chk.setChecked(os.getenv("NIKKI_EMBED_RECALL", "false").strip().lower() == "true")
        self._embed_recall_chk.blockSignals(False)
        self._proactive_vision_chk.blockSignals(True)
        self._proactive_vision_chk.setChecked(os.getenv("NIKKI_PROACTIVE_VISION", "false").strip().lower() == "true")
        self._proactive_vision_chk.blockSignals(False)
        self._voice_interrupt_chk.blockSignals(True)
        self._voice_interrupt_chk.setChecked(settings.get_bool("NIKKI_VOICE_INTERRUPT"))
        self._voice_interrupt_chk.blockSignals(False)

        self._check_all_model_statuses()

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
            self._mic_meter.setValue(0)

    def _append_chat_message(self, role: str, text: str) -> None:
        if role != "user":
            self._last_spoken_text = text
        self._chat_history.add(role, str(text or ""))

    def _toggle_avatar_visibility(self) -> None:
        if self._bubble is None:
            return
        is_visible = self._bubble.isVisible()
        new_visible = not is_visible
        self._bubble.set_avatar_visible(new_visible)
        if new_visible:
            self._avatar_toggle_btn.setText("Hide Nikki")
            self._avatar_info_lbl.setText("Nikki is on your desktop")
            self._avatar_info_lbl.setStyleSheet("font-weight: 700; color: #10b981;")
        else:
            self._avatar_toggle_btn.setText("Show Nikki")
            self._avatar_info_lbl.setText("Nikki is hidden (only this window)")
            self._avatar_info_lbl.setStyleSheet("font-weight: 700; color: #f59e0b;")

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
        self._append_chat_message("user", text)
        self._worker.submit_typed(text)

    def _on_send_chat(self) -> None:
        text = self._chat_input.text().strip()
        if text:
            self._chat_input.clear()
            self._send_user_message(text)

    def _on_toggle_mute(self, checked: bool) -> None:
        if self._worker:
            self._worker.state.muted = checked

    def _on_toggle_conv_mode(self, checked: bool) -> None:
        if self._worker:
            self._worker.conversation_mode = checked

    def _refresh_mic_devices(self) -> None:
        current = os.getenv("NIKKI_MIC", "").strip()
        self._mic_combo.blockSignals(True)
        self._mic_combo.clear()
        self._mic_combo.addItem("Windows default microphone", -1)
        for idx, name in stt.list_microphones():
            self._mic_combo.addItem(name, idx)
        match = self._mic_combo.findText(current) if current else 0
        self._mic_combo.setCurrentIndex(max(match, 0))
        self._mic_combo.blockSignals(False)

    def _on_mic_device_changed(self, index: int) -> None:
        dev_idx = self._mic_combo.currentData()
        stt.set_microphone_device(dev_idx if dev_idx != -1 else None)
        self._persist_env_value("NIKKI_MIC", self._mic_combo.currentText() if dev_idx not in (None, -1) else "")
        if hasattr(self, "_tab_level_meter") and self._tab_level_meter and self._tab_level_meter.is_running:
            target_dev = dev_idx if dev_idx is not None and dev_idx != -1 else None
            self._tab_level_meter.stop()
            self._tab_level_meter.start(device=target_dev)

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
        self._mic_meter.setValue(0)

    def _on_tab_changed(self, index: int) -> None:
        if index == 1:
            self._start_mic_monitoring()
        else:
            if not hasattr(self, "_test_mic_btn") or self._test_mic_btn.isEnabled():
                self._stop_mic_monitoring()
        if index == 2:
            self._check_all_model_statuses()
            if not os.environ.get("PYTEST_CURRENT_TEST"):
                self._check_ollama_status_bg()

    def _on_stt_backend_changed(self, index: int) -> None:
        backend = "whisper" if index == 0 else "google"
        os.environ["NIKKI_STT_BACKEND"] = backend

    def _poll_mic_level(self) -> None:
        level = 0.0
        if hasattr(self, "_tab_level_meter") and self._tab_level_meter is not None and self._tab_level_meter.is_running:
            level = self._tab_level_meter.level
        elif self._worker and hasattr(self._worker, "level_meter") and self._worker.level_meter is not None:
            level = getattr(self._worker.level_meter, "level", 0.0)
        self._mic_meter.setValue(min(int(level * 100), 100))

    def _on_test_microphone(self) -> None:
        self._test_mic_btn.setEnabled(False)
        self._test_mic_result.setText("Listening for 3 seconds... please speak into your microphone.")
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
        if os.environ.get("PYTEST_CURRENT_TEST"):
            self._fill_camera_devices(camera.list_available_cameras())
            return
        self._cam_combo.blockSignals(True)
        self._cam_combo.clear()
        self._cam_combo.addItem("Looking for cameras…", None)
        self._cam_combo.blockSignals(False)

        def run() -> None:
            try:
                found = camera.list_available_cameras()
            except Exception:
                found = []
            self.cameras_found.emit(found)

        threading.Thread(target=run, name="hub-cameras", daemon=True).start()

    def _fill_camera_devices(self, cams: list) -> None:
        self._cam_combo.blockSignals(True)
        self._cam_combo.clear()
        if not cams:
            self._cam_combo.addItem("No camera found", 0)
        else:
            for c in cams:
                self._cam_combo.addItem(f"{c['name']} [{c['backend']}]", c["index"])
        self._cam_combo.blockSignals(False)

    def _on_camera_device_changed(self, index: int) -> None:
        idx = self._cam_combo.currentData()
        if idx is not None:
            os.environ["NIKKI_CAMERA_INDEX"] = str(idx)

    def _on_camera_backend_changed(self, text: str) -> None:
        backend = text.split()[0].lower()
        os.environ["NIKKI_CAMERA_BACKEND"] = backend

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
        self._cam_preview_btn.setText("⏹ Stop Camera Preview")
        self._cam_preview_btn.setStyleSheet("font-weight: bold; background-color: #ef4444; color: white;")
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
        self._cam_preview_btn.setText("▶ Start Camera Preview")
        self._cam_preview_btn.setStyleSheet("font-weight: bold; background-color: #6366f1; color: white;")
        self._cam_preview.reset_view("Camera Preview Stopped")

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
        os.environ["NIKKI_PRESENCE_SCAN"] = "true" if checked else "false"

    def _on_toggle_proactive_vision(self, checked: bool) -> None:
        os.environ["NIKKI_PROACTIVE_VISION"] = "true" if checked else "false"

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
        self._btn_dl_smol.setEnabled(False)
        self._btn_dl_llama.setEnabled(False)
        self._btn_dl_qwen.setEnabled(False)
        self._btn_dl_deepseek.setEnabled(False)
        self._ollama_dl_progress.setVisible(True)
        self._ollama_dl_progress.setValue(5)
        self._ollama_dl_status_lbl.setVisible(True)
        self._ollama_dl_status_lbl.setText(f"Connecting to Ollama to download '{model_tag}'...")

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
        self._ollama_dl_progress.setValue(pct)
        self._ollama_dl_status_lbl.setText(status_text)

    def _on_ollama_pull_finished(self, ok: bool, msg: str) -> None:
        self._btn_dl_smol.setEnabled(True)
        self._btn_dl_llama.setEnabled(True)
        self._btn_dl_qwen.setEnabled(True)
        self._btn_dl_deepseek.setEnabled(True)
        self._ollama_dl_progress.setVisible(False)
        self._ollama_dl_status_lbl.setVisible(False)

        if ok:
            tag = msg.split(": ", 1)[0].strip()
            self._llm_model_input.setText(tag)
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
        voice = found.get("voice")
        label_map = {"kokoro": "natural voice", "omnivoice": "studio voice", "light": "basic Windows voice"}
        if voice is None:
            self._tts_status_lbl.setText("Not downloaded / Offline fallback")
        elif voice[0] and voice[1] in label_map:
            self._tts_status_lbl.setText(f"✓ Voice ready ({label_map[voice[1]]})")
            self._tts_status_lbl.setStyleSheet("color: #10b981; font-weight: 600;")
        else:
            self._tts_status_lbl.setText("Voice weights not downloaded (Windows fallback active)")
            self._tts_status_lbl.setStyleSheet("color: #f59e0b; font-weight: 600;")

        embed = found.get("embed")
        if embed is None:
            self._embed_status_lbl.setText("Offline hashed recall active")
        elif embed:
            self._embed_status_lbl.setText("✓ Memory ready")
            self._embed_status_lbl.setStyleSheet("color: #10b981; font-weight: 600;")
            self._embed_download_btn.setText("✓ Installed")
        else:
            self._embed_status_lbl.setText("Not downloaded yet (optional, ~87 MB)")
            self._embed_status_lbl.setStyleSheet("color: #f59e0b; font-weight: 600;")
            self._embed_download_btn.setText("📥 Download memory model (~87 MB)")

        stt_ready = found.get("stt")
        if stt_ready is None:
            self._stt_status_lbl.setText("Offline")
        elif stt_ready:
            self._stt_status_lbl.setText("✓ Speech recognition ready")
            self._stt_status_lbl.setStyleSheet("color: #10b981; font-weight: 600;")
        else:
            self._stt_status_lbl.setText("Model downloading or uninitialized")
            self._stt_status_lbl.setStyleSheet("color: #f59e0b; font-weight: 600;")

        if found.get("local_brain"):
            self._local_brain_status_lbl.setText("✓ Built-in brain is running")
            self._local_brain_status_lbl.setStyleSheet("color: #10b981; font-weight: 600;")
            self._toggle_local_brain_btn.setText("Stop built-in brain")
        else:
            self._local_brain_status_lbl.setText("Built-in brain: off")
            self._local_brain_status_lbl.setStyleSheet("color: #64748b;")
            self._toggle_local_brain_btn.setText("Start built-in brain")

        cur_url = os.getenv("NIKKI_LLM_BASE_URL", "")
        cur_model = os.getenv("NIKKI_LLM_MODEL", "")

        if found.get("ollama") and ("11434" in cur_url or not cur_url):
            self._brain_status_lbl.setText(f"AI brain: Local Ollama ({cur_model or 'Connected'})")
            self._brain_status_lbl.setStyleSheet("color: #10b981;")
            self._hub_overview_lbl.setText(f"Connected to Ollama on this PC ({cur_model or 'llama3.2'}). Fully private.")
            self._hub_overview_lbl.setStyleSheet("color: #10b981;")
            if hasattr(self, "_header_brain_pill"):
                self._header_brain_pill.setText(f"Local: {cur_model or 'llama3.2'}")
                self._header_brain_pill.setStyleSheet("QPushButton { background: #064e3b; color: #6ee7b7; font-size: 11px; font-weight: 700; padding: 2px 10px; border-radius: 12px; border: 1px solid #10b981; }")
        elif found.get("local_brain"):
            self._brain_status_lbl.setText("AI brain: built-in brain")
            self._brain_status_lbl.setStyleSheet("color: #10b981;")
            self._hub_overview_lbl.setText("Using the built-in brain on this PC. Fully private.")
            self._hub_overview_lbl.setStyleSheet("color: #10b981;")
            if hasattr(self, "_header_brain_pill"):
                self._header_brain_pill.setText("Built-in brain")
                self._header_brain_pill.setStyleSheet("QPushButton { background: #064e3b; color: #6ee7b7; font-size: 11px; font-weight: 700; padding: 2px 10px; border-radius: 12px; border: 1px solid #10b981; }")
        elif found.get("llm"):
            self._brain_status_lbl.setText("AI brain: cloud API")
            self._brain_status_lbl.setStyleSheet("color: #38bdf8;")
            self._hub_overview_lbl.setText("Using a cloud AI with your API key.")
            self._hub_overview_lbl.setStyleSheet("color: #38bdf8;")
            if hasattr(self, "_header_brain_pill"):
                self._header_brain_pill.setText("Cloud API")
                self._header_brain_pill.setStyleSheet("QPushButton { background: #0c4a6e; color: #7dd3fc; font-size: 11px; font-weight: 700; padding: 2px 10px; border-radius: 12px; border: 1px solid #0284c7; }")
        else:
            self._brain_status_lbl.setText("AI brain: off. Set one up on the AI Brain page.")
            self._brain_status_lbl.setStyleSheet("color: #f59e0b;")
            self._hub_overview_lbl.setText("No AI brain connected: basic mode. Commands work, free chat doesn't. Start Ollama or add an API key below.")
            self._hub_overview_lbl.setStyleSheet("color: #f59e0b;")
            if hasattr(self, "_header_brain_pill"):
                self._header_brain_pill.setText("Basic mode")
                self._header_brain_pill.setStyleSheet("QPushButton { background: #451a03; color: #fcd34d; font-size: 11px; font-weight: 700; padding: 2px 10px; border-radius: 12px; border: 1px solid #f59e0b; }")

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
        tts.say(f"Hello {config.OWNER_NAME}! My voice is connected and working beautifully.")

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
        val = "true" if enabled else "false"
        os.environ[key] = val
        try:
            from nikki.core.env_file import update_env
            update_env(keystore.ENV_PATH, {key: val})
        except Exception:
            pass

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
        if key:
            os.environ["NIKKI_LLM_API_KEY"] = key
            keystore.set_secret("NIKKI_LLM_API_KEY", key)

        try:
            from nikki.core.env_file import update_env
            updates = {
                "NIKKI_LLM_BASE_URL": url,
                "NIKKI_LLM_MODEL": model,
                "NIKKI_LLM_BACKEND": backend,
                "NIKKI_RESPONSE_LENGTH": resp_len,
            }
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
            local_brain.start()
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
        updates = {}
        if name:
            os.environ["NIKKI_OWNER_NAME"] = name
            updates["NIKKI_OWNER_NAME"] = name
        if city:
            os.environ["NIKKI_HOME_LOCATION"] = city
            updates["NIKKI_HOME_LOCATION"] = city
        if updates:
            try:
                from nikki.core.env_file import update_env
                update_env(keystore.ENV_PATH, updates)
            except Exception:
                pass
        QMessageBox.information(self, "Profile Saved", f"Profile updated for {name} ({city}).")

    def _on_open_logs(self) -> None:
        log_dir = str(config.DATA_DIR)
        if sys.platform == "win32":
            os.startfile(log_dir)
        else:
            subprocess.Popen(["xdg-open", log_dir])

    def _on_open_permissions_dialog(self) -> None:
        from nikki.ui.ui_permissions_dialog import WindowsPermissionsDialog
        dlg = WindowsPermissionsDialog(parent=self)
        if dlg.exec():
            from nikki.core import permissions as perms_mod
            current_perms = perms_mod.get_all_permissions()
            for key, chk in getattr(self, "_perm_chks", {}).items():
                chk.setChecked(current_perms.get(key, False))

    def _refresh_device_lists(self) -> None:
        self._refresh_mic_devices()
        self._refresh_speaker_devices()
        self._refresh_camera_devices()

    def _on_quit_app(self) -> None:
        """Trigger complete exit of Nikki."""
        if hasattr(self, "_companion") and self._companion:
            self._companion.request_quit()
        else:
            QApplication.quit()

    def closeEvent(self, event) -> None:
        if self._cam_preview_running:
            self._stop_camera_preview()
        if self._tray_close_chk.isChecked():
            event.ignore()
            self.hide()
        else:
            event.accept()
            self._on_quit_app()
