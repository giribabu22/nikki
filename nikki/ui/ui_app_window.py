"""Nikki App Layer: The primary desktop application control center and companion hub.

Provides a full desktop application layer to configure basic functionalities,
control microphone and camera devices with live test previews, toggle desktop
avatar visibility (hide/show), manage AI models (STT, TTS, LLMs), run 1-click
system diagnostics and auto-fixes, and download external voice and model libraries
directly within the app with no technical knowledge required.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading

import cv2
import numpy as np
from PySide6.QtCore import QPoint, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QImage, QPixmap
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
    QSlider,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from nikki.ai import ollama_manager
from nikki.core import config, keystore, resources
from nikki.interaction import stt, tts
from nikki.perception import camera
from nikki.ui import theme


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
        self.setWindowTitle("🩺 Nikki System Doctor & Auto-Fix")
        self.resize(540, 560)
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

        # Header
        header = QHBoxLayout()
        icon = QLabel("🩺")
        icon.setStyleSheet("font-size: 28px;")
        header.addWidget(icon)

        title_col = QVBoxLayout()
        title = QLabel("Nikki System Doctor")
        title.setStyleSheet("font-size: 16px; font-weight: 800; color: #a5b4fc;")
        subtitle = QLabel("Scans and automatically resolves connection, mic, voice, and AI issues.")
        subtitle.setStyleSheet("font-size: 12px; color: #94a3b8;")
        title_col.addWidget(title)
        title_col.addWidget(subtitle)
        header.addLayout(title_col, 1)
        layout.addLayout(header)

        # Results container
        self._cards_layout = QVBoxLayout()
        self._cards_layout.setSpacing(8)

        self._items = {
            "mic": self._create_status_row("🎙️ Microphone & Audio Input", "Scanning..."),
            "voice": self._create_status_row("🗣️ Speech Synthesis (Voice)", "Scanning..."),
            "stt": self._create_status_row("👂 Speech Recognition (Hearing)", "Scanning..."),
            "brain": self._create_status_row("🧠 AI Mind & Model Connection", "Scanning..."),
            "cam": self._create_status_row("📷 Camera & Vision Device", "Scanning..."),
            "mcp": self._create_status_row("⚡ Local Automation & MCP Tools", "Scanning..."),
            "pc": self._create_status_row("💻 PC Memory & Resources", "Scanning..."),
        }
        for row in self._items.values():
            self._cards_layout.addWidget(row["frame"])
        layout.addLayout(self._cards_layout)

        # Auto-Fix Button & Progress
        self._progress = QProgressBar()
        self._progress.setVisible(False)
        self._progress.setFixedHeight(12)
        layout.addWidget(self._progress)

        self._status_summary = QLabel("Click 'Scan Now' to check all systems.")
        self._status_summary.setStyleSheet("color: #94a3b8; font-size: 12px; font-weight: 600;")
        layout.addWidget(self._status_summary)

        btn_box = QHBoxLayout()
        self._scan_btn = QPushButton("🔍 Scan All Systems")
        self._scan_btn.clicked.connect(self.run_diagnostics)
        btn_box.addWidget(self._scan_btn)

        self._auto_fix_btn = QPushButton("⚡ Auto-Fix All Issues")
        self._auto_fix_btn.setStyleSheet("background-color: #10b981; color: white; font-weight: bold;")
        self._auto_fix_btn.clicked.connect(self.run_auto_fix)
        btn_box.addWidget(self._auto_fix_btn)

        close_btn = QPushButton("Done")
        close_btn.clicked.connect(self.accept)
        btn_box.addWidget(close_btn)
        layout.addLayout(btn_box)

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
        self._status_summary.setText("Diagnosing all subsystems in background...")
        self._status_summary.setStyleSheet("color: #3b82f6; font-size: 12px;")

        def _do_scan():
            results = {}
            # 1. Mic
            try:
                mics = stt.list_microphones()
                results["mic"] = (True, f"Ready ({len(mics)} device(s))") if mics else (False, "No microphone detected")
            except Exception as e:
                results["mic"] = (False, str(e)[:30])

            # 2. Voice
            try:
                backend = tts.voice_backend()
                label = {"kokoro": "Kokoro", "omnivoice": "OmniVoice", "light": "Windows voice"}.get(backend)
                results["voice"] = (True, f"Ready ({label})") if label else (False, "No voice installed")
            except Exception:
                results["voice"] = (False, "Offline fallback")

            # 3. STT
            try:
                stt_ok = stt.ready()
                results["stt"] = (True, f"Ready ({config.STT_MODEL})") if stt_ok else (False, "Needs warmup / download")
            except Exception as e:
                results["stt"] = (False, str(e)[:30])

            # 4. Brain
            try:
                if ollama_manager.is_running():
                    alive, ping_ms = ollama_manager.ping()
                    models = ollama_manager.list_models()
                    if models:
                        results["brain"] = (True, f"Ollama Online ({models[0]} - {ping_ms}ms)")
                    else:
                        results["brain"] = (False, "Ollama running, but no models installed")
                else:
                    cur_key = keystore.get_secret("NIKKI_LLM_API_KEY") or os.getenv("NIKKI_LLM_API_KEY", "")
                    if cur_key and cur_key not in ("ollama", "lm-studio"):
                        results["brain"] = (True, "Cloud LLM Active")
                    else:
                        ollama_inst = ollama_manager.is_installed()
                        if ollama_inst:
                            results["brain"] = (False, "Ollama stopped. Click Auto-Fix to start")
                        else:
                            results["brain"] = (False, "Ollama not installed / No cloud key")
            except Exception as e:
                results["brain"] = (False, str(e)[:30])

            # 5. Camera
            try:
                cams = camera.list_available_cameras(max_index=1)
                results["cam"] = (True, f"Ready ({len(cams)} camera(s))") if cams else (False, "No webcam found")
            except Exception:
                results["cam"] = (False, "Camera unavailable")

            # 6. Local Automation & MCP Tools
            try:
                from nikki.core.mcp import MCPClient
                client = MCPClient.get_instance()
                active = client.list_active_tools()
                results["mcp"] = (True, f"Ready ({len(active)} tools active)")
            except Exception as e:
                results["mcp"] = (False, f"Subsystem offline: {str(e)[:25]}")

            # 7. PC Resources
            try:
                total_ram = resources.total_ram_gb()
                avail_ram = resources.available_ram_gb()
                results["pc"] = (True, f"{total_ram:.1f} GB RAM ({avail_ram:.1f} GB free)")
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
            self._status_summary.setText("🎉 All systems green and functioning perfectly!")
            self._status_summary.setStyleSheet("color: #10b981; font-weight: bold; font-size: 12px;")
            self._auto_fix_btn.setEnabled(False)
        else:
            self._status_summary.setText(f"Found {issues_count} issue(s). Click 'Auto-Fix All Issues' below.")
            self._status_summary.setStyleSheet("color: #f59e0b; font-weight: bold; font-size: 12px;")
            self._auto_fix_btn.setEnabled(True)

    def run_auto_fix(self) -> None:
        self._auto_fix_btn.setEnabled(False)
        self._progress.setVisible(True)
        self._progress.setValue(20)
        self._status_summary.setText("Applying auto-fixes (starting Ollama, warming models)...")

        def _do_fix():
            fixed_actions = []
            # 1. Start Ollama if installed and stopped
            if ollama_manager.is_installed() and not ollama_manager.is_running():
                ok, msg = ollama_manager.start_ollama()
                if ok:
                    fixed_actions.append("Started Ollama Service")

            # 2. Pre-warm Whisper if needed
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
        self._status_summary.setText(f"✓ Auto-fix complete: {msg}")
        self._status_summary.setStyleSheet("color: #10b981; font-weight: bold; font-size: 12px;")
        self.run_diagnostics()


class InteractiveSetupWizard(QDialog):
    """Clean 4-step first-launch welcome walkthrough for non-technical users."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("🚀 Welcome to Nikki! Setup Walkthrough")
        self.resize(580, 520)
        self.setStyleSheet(
            "QDialog { background-color: #0b0f19; color: #f8fafc; font-family: 'Segoe UI', system-ui, sans-serif; }"
            "QFrame { background-color: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 14px; }"
            "QLabel { color: #f8fafc; }"
            "QPushButton { background-color: #334155; color: white; border: 1px solid #475569; border-radius: 8px; padding: 8px 16px; font-weight: 600; }"
            "QPushButton:hover { background-color: #475569; border-color: #818cf8; }"
        )
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(20, 20, 20, 20)

        # Top Banner
        top_banner = QFrame()
        top_l = QHBoxLayout(top_banner)
        top_icon = QLabel("🌸")
        top_icon.setStyleSheet("font-size: 32px;")
        top_l.addWidget(top_icon)

        top_text = QVBoxLayout()
        top_t = QLabel("Welcome to Nikki!")
        top_t.setStyleSheet("font-size: 18px; font-weight: 800; color: #a5b4fc;")
        top_d = QLabel("Let's get your companion ready in 60 seconds.")
        top_d.setStyleSheet("font-size: 12px; color: #94a3b8;")
        top_text.addWidget(top_t)
        top_text.addWidget(top_d)
        top_l.addLayout(top_text, 1)
        layout.addWidget(top_banner)

        # Step 1: Voice Tone
        s1 = QFrame()
        s1_l = QVBoxLayout(s1)
        s1_t = QLabel("Step 1: Hearing & Voice Test")
        s1_t.setStyleSheet("font-weight: 700; color: #f8fafc; font-size: 13px;")
        s1_d = QLabel("Nikki speaks with high-definition voice and listens with private on-device Whisper.")
        s1_d.setStyleSheet("color: #94a3b8; font-size: 12px;")
        s1_l.addWidget(s1_t)
        s1_l.addWidget(s1_d)

        s1_btn_row = QHBoxLayout()
        test_v = QPushButton("🔊 Test Voice Aloud")
        test_v.clicked.connect(lambda: tts.say(f"Hi {config.OWNER_NAME}! I'm happy to meet you."))
        s1_btn_row.addWidget(test_v)
        s1_l.addLayout(s1_btn_row)
        layout.addWidget(s1)

        # Step 2: AI Brain Selection
        s2 = QFrame()
        s2_l = QVBoxLayout(s2)
        s2_t = QLabel("Step 2: Connect Nikki's Mind (AI Brain)")
        s2_t.setStyleSheet("font-weight: 700; color: #f8fafc; font-size: 13px;")

        hw_info = ollama_manager.get_hardware_recommendation()
        hw_lbl = QLabel(f"💡 Recommended for your PC: {hw_info['title']}")
        hw_lbl.setStyleSheet("color: #a5b4fc; font-weight: 600; font-size: 12px;")
        s2_l.addWidget(s2_t)
        s2_l.addWidget(hw_lbl)

        s2_row = QHBoxLayout()
        btn_ollama = QPushButton("🦙 Start Local Ollama (Private)")
        btn_ollama.setStyleSheet("background-color: #10b981; color: white; font-weight: bold;")
        btn_ollama.clicked.connect(self._start_ollama_quick)
        s2_row.addWidget(btn_ollama)

        btn_gemini = QPushButton("✨ Use Google Gemini Key")
        btn_gemini.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://aistudio.google.com/app/apikey")))
        s2_row.addWidget(btn_gemini)
        s2_l.addLayout(s2_row)
        layout.addWidget(s2)

        # Step 3: Finish
        layout.addStretch()
        finish_btn = QPushButton("Done! Start Chatting with Nikki ➤")
        finish_btn.setStyleSheet("background-color: #6366f1; color: white; font-weight: 800; padding: 10px 20px; font-size: 14px; border: none;")
        finish_btn.clicked.connect(self.accept)
        layout.addWidget(finish_btn)

    def _start_ollama_quick(self) -> None:
        ok, msg = ollama_manager.start_ollama()
        QMessageBox.information(self, "Ollama Status", msg)


class NikkiAppWindow(QMainWindow):
    """Main Nikki App Layer Window."""

    frame_ready = Signal(object)
    speech_status_changed = Signal(str)
    message_received = Signal(str, str)  # role, text
    mic_test_finished = Signal(str)
    tts_progress_updated = Signal(int, str)
    tts_finished = Signal(bool, str)
    stt_progress_updated = Signal(int, str)
    stt_finished = Signal(bool, str)
    llm_test_finished = Signal(bool, str, str)
    llm_models_fetched = Signal(bool, list, str)
    deps_progress_updated = Signal(str)
    deps_finished = Signal(bool, str)

    # Ollama signals
    ollama_status_checked = Signal(bool, str, list)
    ollama_pull_progress = Signal(int, str)
    ollama_pull_finished = Signal(bool, str)
    ollama_service_started = Signal(bool, str)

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

        self.setWindowTitle("Nikki Companion Hub")
        self.resize(980, 740)
        self.setMinimumSize(860, 620)

        # Camera preview timer & capture handle
        self._cam_timer = QTimer(self)
        self._cam_timer.timeout.connect(self._fetch_camera_frame)
        self._cam_capture: cv2.VideoCapture | None = None
        self._cam_preview_running = False

        # Audio level timer for live meter
        self._mic_level_timer = QTimer(self)
        self._mic_level_timer.timeout.connect(self._poll_mic_level)
        self._mic_test_thread: threading.Thread | None = None
        self._tab_level_meter = None

        self._last_spoken_text = ""

        self._setup_ui()
        self._connect_signals()
        self._refresh_device_lists()
        self._sync_states_from_companion()

        # Start periodic status check for models & Ollama if not running under pytest
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            QTimer.singleShot(800, self._check_all_model_statuses)
            QTimer.singleShot(1000, self._check_ollama_status_bg)

    def _setup_ui(self) -> None:
        pal = theme.current()
        self.setStyleSheet(
            f"QMainWindow {{ background-color: #0b0f19; color: #f1f5f9; font-family: 'Segoe UI', system-ui, sans-serif; }}"
            f"QTabWidget::pane {{ border: 1px solid #1e293b; background: #0f172a; border-radius: 12px; }}"
            f"QTabBar::tab {{ background: #1e293b; color: #94a3b8; padding: 10px 20px; margin-right: 6px; border-top-left-radius: 8px; border-top-right-radius: 8px; font-weight: 600; font-size: 13px; }}"
            f"QTabBar::tab:selected {{ background: #6366f1; color: #ffffff; font-weight: bold; }}"
            f"QTabBar::tab:hover:!selected {{ background: #334155; color: #f8fafc; }}"
            f"QGroupBox {{ font-weight: bold; font-size: 13px; border: 1px solid #334155; border-radius: 10px; margin-top: 14px; padding-top: 16px; background-color: #1e293b; color: #f8fafc; }}"
            f"QGroupBox::title {{ subcontrol-origin: margin; left: 14px; padding: 0 6px; color: #a5b4fc; }}"
            f"QPushButton {{ background-color: #334155; color: #f8fafc; border: 1px solid #475569; border-radius: 8px; padding: 8px 16px; font-weight: 600; font-size: 12px; }}"
            f"QPushButton:hover {{ background-color: #475569; border-color: #818cf8; }}"
            f"QPushButton:pressed {{ background-color: #6366f1; color: #ffffff; }}"
            f"QPushButton:disabled {{ background-color: #1e293b; color: #64748b; border-color: #334155; }}"
            f"QLineEdit, QComboBox, QTextEdit {{ background: #0b0f19; color: #f8fafc; border: 1px solid #334155; border-radius: 8px; padding: 7px 10px; font-size: 13px; }}"
            f"QLineEdit:focus, QComboBox:focus, QTextEdit:focus {{ border: 1px solid #818cf8; }}"
            f"QProgressBar {{ border: 1px solid #334155; border-radius: 8px; text-align: center; background: #0b0f19; color: #f8fafc; font-size: 11px; font-weight: bold; }}"
            f"QProgressBar::chunk {{ background-color: #6366f1; border-radius: 7px; }}"
            f"QCheckBox {{ color: #e2e8f0; font-size: 13px; spacing: 8px; }}"
            f"QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 4px; border: 1px solid #475569; background-color: #0b0f19; }}"
            f"QCheckBox::indicator:checked {{ background-color: #6366f1; border-color: #6366f1; }}"
            f"QScrollBar:vertical {{ border: none; background: #0b0f19; width: 10px; border-radius: 5px; }}"
            f"QScrollBar::handle:vertical {{ background: #334155; min-height: 20px; border-radius: 5px; }}"
            f"QScrollBar::handle:vertical:hover {{ background: #475569; }}"
        )

        central = QWidget(self)
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(18, 14, 18, 18)
        root_layout.setSpacing(12)

        # Header bar
        header = QHBoxLayout()
        header.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_lbl = QLabel("✨ Nikki Companion Hub")
        title_lbl.setStyleSheet("font-size: 21px; font-weight: 800; color: #c4b5fd; letter-spacing: 0.5px;")

        status_sub_row = QHBoxLayout()
        status_sub_row.setSpacing(8)
        self._status_badge = QLabel("● Ready")
        self._status_badge.setStyleSheet("color: #10b981; font-weight: 700; font-size: 12px;")
        status_sub_row.addWidget(self._status_badge)

        # Clickable Header Brain Status Pill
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

        # System Doctor Button
        self._doctor_btn = QPushButton("🩺 System Doctor")
        self._doctor_btn.setStyleSheet(
            "QPushButton { background-color: #1e293b; color: #38bdf8; font-weight: 700; padding: 8px 14px; border-radius: 8px; border: 1px solid #0284c7; }"
            "QPushButton:hover { background-color: #0369a1; color: white; }"
        )
        self._doctor_btn.setToolTip("Run 1-click comprehensive scan and auto-fix all connection & voice issues")
        self._doctor_btn.clicked.connect(self._open_system_doctor)
        header.addWidget(self._doctor_btn)

        # Desktop Avatar Visibility Toggle
        self._avatar_toggle_btn = QPushButton("👁️ Hide Desktop Avatar")
        self._avatar_toggle_btn.setToolTip("Show or hide the floating desktop avatar overlay")
        self._avatar_toggle_btn.clicked.connect(self._toggle_avatar_visibility)
        header.addWidget(self._avatar_toggle_btn)

        # In-App Voice Talk Button
        self._talk_btn = QPushButton("🎙️ Talk")
        self._talk_btn.setStyleSheet(
            "QPushButton { background-color: #6366f1; color: #ffffff; font-weight: bold; padding: 9px 20px; border-radius: 9px; font-size: 13px; border: none; }"
            "QPushButton:hover { background-color: #4f46e5; }"
        )
        self._talk_btn.setToolTip("Click to speak with Nikki directly")
        self._talk_btn.clicked.connect(self._trigger_voice_talk)
        header.addWidget(self._talk_btn)

        # Quit / Exit App Button
        self._quit_btn = QPushButton("✕ Exit App")
        self._quit_btn.setStyleSheet(
            "QPushButton { background-color: #1e293b; color: #94a3b8; font-weight: 600; padding: 9px 14px; border-radius: 9px; border: 1px solid #334155; }"
            "QPushButton:hover { background-color: #ef4444; color: #ffffff; border-color: #dc2626; }"
        )
        self._quit_btn.setToolTip("Quit and exit Nikki completely")
        self._quit_btn.clicked.connect(self._on_quit_app)
        header.addWidget(self._quit_btn)

        root_layout.addLayout(header)

        # Tabs
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_assistant_tab(pal), "💬 Assistant & Chat")
        self.tabs.addTab(self._build_devices_tab(pal), "🎛️ Devices & Hardware")
        self.tabs.addTab(self._build_models_tab(pal), "🧠 AI & Model Hub")
        self.tabs.addTab(self._build_settings_tab(pal), "⚙️ Settings")
        self.tabs.addTab(self._build_guide_tab(pal), "💡 How to Use & Guide")
        root_layout.addWidget(self.tabs)

    def _open_system_doctor(self) -> None:
        dlg = SystemDoctorDialog(self)
        dlg.exec()
        self._check_all_model_statuses()

    # --------------------------------------------------------------------------
    # Tab 1: Assistant & Chat
    # --------------------------------------------------------------------------
    def _build_assistant_tab(self, pal: theme.Palette) -> QWidget:
        tab = QWidget()
        layout = QHBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(16)

        # Left: Chat interaction
        chat_col = QVBoxLayout()
        chat_col.setSpacing(10)

        chat_header_row = QHBoxLayout()
        chat_lbl = QLabel("💬 Live Conversation with Nikki")
        chat_lbl.setStyleSheet("font-weight: 700; color: #f8fafc; font-size: 14px;")
        chat_header_row.addWidget(chat_lbl)
        chat_header_row.addStretch()

        self._repeat_last_btn = QPushButton("🔊 Listen Again")
        self._repeat_last_btn.setStyleSheet("padding: 4px 10px; font-size: 11px; background: #1e293b; border: 1px solid #334155;")
        self._repeat_last_btn.setToolTip("Repeat Nikki's last reply aloud")
        self._repeat_last_btn.clicked.connect(self._repeat_last_reply)
        chat_header_row.addWidget(self._repeat_last_btn)

        clear_chat_btn = QPushButton("Clear")
        clear_chat_btn.setStyleSheet("padding: 4px 10px; font-size: 11px; background: transparent; border: 1px solid #334155;")
        clear_chat_btn.clicked.connect(lambda: self._chat_history.clear())
        chat_header_row.addWidget(clear_chat_btn)
        chat_col.addLayout(chat_header_row)

        self._chat_history = QTextEdit()
        self._chat_history.setReadOnly(True)
        self._chat_history.setStyleSheet(
            "background-color: #0b0f19; border: 1px solid #1e293b; border-radius: 10px; font-size: 13px; padding: 12px; line-height: 1.5;"
        )
        self._chat_history.append(
            "<div style='color: #a5b4fc; margin-bottom: 8px;'>✨ <b>Nikki is ready!</b> Say something using voice or type a message below.</div>"
        )
        chat_col.addWidget(self._chat_history, 1)

        # Suggestions chips
        chips_layout = QHBoxLayout()
        chips_layout.setSpacing(8)
        for label, prompt in [
            ("🖥️ Look at Screen", "look at my screen and tell me what you see"),
            ("⚡ PC Health", "check my CPU, RAM and battery percentage"),
            ("☀️ Weather", "what's the weather?"),
            ("🎵 Play Music", "play some chill study music on YouTube"),
            ("📰 Daily Briefing", "give me my daily briefing"),
            ("😂 Tell a Joke", "tell me a funny joke"),
        ]:
            b = QPushButton(label)
            b.setStyleSheet(
                "QPushButton { background: #1e293b; color: #cbd5e1; font-size: 11px; padding: 5px 10px; border-radius: 14px; border: 1px solid #334155; }"
                "QPushButton:hover { background: #334155; border-color: #818cf8; color: #ffffff; }"
            )
            b.clicked.connect(lambda _=False, p=prompt: self._send_user_message(p))
            chips_layout.addWidget(b)
        chips_layout.addStretch()
        chat_col.addLayout(chips_layout)

        # Message input row
        input_row = QHBoxLayout()
        input_row.setSpacing(10)
        self._chat_input = QLineEdit()
        self._chat_input.setPlaceholderText("Message Nikki... (Press Enter to send)")
        self._chat_input.returnPressed.connect(self._on_send_chat)
        input_row.addWidget(self._chat_input, 1)

        send_btn = QPushButton("Send ➤")
        send_btn.setStyleSheet(
            "QPushButton { background-color: #6366f1; color: #ffffff; font-weight: bold; padding: 8px 18px; border-radius: 8px; border: none; }"
            "QPushButton:hover { background-color: #4f46e5; }"
        )
        send_btn.clicked.connect(self._on_send_chat)
        input_row.addWidget(send_btn)
        chat_col.addLayout(input_row)

        layout.addLayout(chat_col, 3)

        # Right: Quick Avatar & Voice Controls
        avatar_col = QVBoxLayout()
        avatar_col.setSpacing(14)

        grp_look = QGroupBox("Avatar & Character Styling")
        grp_look_layout = QVBoxLayout(grp_look)
        grp_look_layout.setSpacing(10)

        # Desktop Avatar Status info
        self._avatar_info_lbl = QLabel("Desktop Avatar: Visible")
        self._avatar_info_lbl.setStyleSheet("font-weight: 700; color: #10b981; font-size: 12px;")
        grp_look_layout.addWidget(self._avatar_info_lbl)

        # AI Brain Status Info
        self._brain_status_lbl = QLabel("🧠 AI Brain: Checking...")
        self._brain_status_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #f59e0b;")
        grp_look_layout.addWidget(self._brain_status_lbl)

        # 3D Model Picker
        grp_look_layout.addWidget(QLabel("3D Model Look:"))
        self._model_combo = QComboBox()
        self._model_combo.addItems(["michelle (Realistic 3D)", "human (CloneX 3D)", "girl (Anime 3D)", "robot (Robot 3D)"])
        self._model_combo.currentTextChanged.connect(self._on_change_3d_model)
        grp_look_layout.addWidget(self._model_combo)

        # 2D Sprite Skin Picker
        grp_look_layout.addWidget(QLabel("2D Sprite Skin:"))
        self._skin_combo = QComboBox()
        self._skin_combo.addItems(["original", "classic", "winter", "cafe"])
        self._skin_combo.currentTextChanged.connect(self._on_change_skin)
        grp_look_layout.addWidget(self._skin_combo)

        # Avatar Size Slider
        grp_look_layout.addWidget(QLabel("Avatar Size Scale:"))
        scale_box = QHBoxLayout()
        self._scale_slider = QSlider(Qt.Horizontal)
        self._scale_slider.setRange(60, 150)
        self._scale_slider.setValue(100)
        self._scale_lbl = QLabel("1.0x")
        self._scale_slider.valueChanged.connect(self._on_scale_slider_changed)
        scale_box.addWidget(self._scale_slider, 1)
        scale_box.addWidget(self._scale_lbl)
        grp_look_layout.addLayout(scale_box)

        # Quick switches
        self._mute_chk = QCheckBox("Mute voice output (Silent mode)")
        self._mute_chk.toggled.connect(self._on_toggle_mute)
        grp_look_layout.addWidget(self._mute_chk)

        self._conv_mode_chk = QCheckBox("Keep listening after replying")
        self._conv_mode_chk.toggled.connect(self._on_toggle_conv_mode)
        grp_look_layout.addWidget(self._conv_mode_chk)

        avatar_col.addWidget(grp_look)

        # Quick Actions & Props
        grp_actions = QGroupBox("Interactive Actions & Props")
        grp_act_layout = QGridLayout(grp_actions)
        grp_act_layout.setSpacing(8)

        self._btn_sit = QPushButton("🪑 Sit in Chair")
        self._btn_sit.setToolTip("Ask Nikki to sit down in her 3D chair")
        self._btn_sit.clicked.connect(lambda: self._trigger_companion_mode("sit"))
        grp_act_layout.addWidget(self._btn_sit, 0, 0)

        self._btn_stand = QPushButton("🧍 Stand Up")
        self._btn_stand.setToolTip("Ask Nikki to stand up and resume normal idle/wandering")
        self._btn_stand.clicked.connect(lambda: self._trigger_companion_mode("stand"))
        grp_act_layout.addWidget(self._btn_stand, 0, 1)

        self._btn_phone = QPushButton("📱 Check Phone")
        self._btn_phone.setToolTip("Nikki checks her glowing smartphone prop")
        self._btn_phone.clicked.connect(lambda: self._trigger_companion_mode("phone"))
        grp_act_layout.addWidget(self._btn_phone, 1, 0)

        self._btn_ball = QPushButton("⚽ Play with Ball")
        self._btn_ball.setToolTip("Nikki plays with her spinning bounce ball prop")
        self._btn_ball.clicked.connect(lambda: self._trigger_companion_mode("ball"))
        grp_act_layout.addWidget(self._btn_ball, 1, 1)

        self._action_status_lbl = QLabel("Active Action: 🧍 Standing (Idle)")
        self._action_status_lbl.setStyleSheet("font-size: 11px; font-weight: 600; color: #10b981; padding-top: 4px;")
        grp_act_layout.addWidget(self._action_status_lbl, 2, 0, 1, 2)

        avatar_col.addWidget(grp_actions)
        avatar_col.addStretch()
        layout.addLayout(avatar_col, 2)

        return tab

    def _repeat_last_reply(self) -> None:
        if self._last_spoken_text:
            tts.say(self._last_spoken_text)
        else:
            tts.say("Hello! I'm Nikki, ready whenever you are.")

    # --------------------------------------------------------------------------
    # Tab 2: Devices & Hardware (Microphone & Camera)
    # --------------------------------------------------------------------------
    def _build_devices_tab(self, pal: theme.Palette) -> QWidget:
        tab = QWidget()
        layout = QHBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(16)

        # Left Box: Microphone Controls
        mic_grp = QGroupBox("🎙️ Microphone & Hearing Input")
        mic_layout = QVBoxLayout(mic_grp)
        mic_layout.setSpacing(12)

        mic_layout.addWidget(QLabel("Select Input Microphone:"))
        self._mic_combo = QComboBox()
        self._mic_combo.currentIndexChanged.connect(self._on_mic_device_changed)
        mic_layout.addWidget(self._mic_combo)

        mic_layout.addWidget(QLabel("Speech Recognition Engine:"))
        self._stt_backend_combo = QComboBox()
        self._stt_backend_combo.addItems(["Local Whisper (Offline & Private)", "Google Web Speech (Cloud Fallback)"])
        self._stt_backend_combo.currentIndexChanged.connect(self._on_stt_backend_changed)
        mic_layout.addWidget(self._stt_backend_combo)

        # Live Level Meter with visualizer styling
        mic_layout.addWidget(QLabel("Live Microphone Input Level:"))
        self._mic_meter = QProgressBar()
        self._mic_meter.setRange(0, 100)
        self._mic_meter.setValue(0)
        self._mic_meter.setFixedHeight(20)
        self._mic_meter.setStyleSheet(
            "QProgressBar { border: 1px solid #334155; border-radius: 10px; text-align: center; background: #0b0f19; font-weight: bold; color: white; }"
            "QProgressBar::chunk { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #10b981, stop:0.7 #3b82f6, stop:1 #ec4899); border-radius: 9px; }"
        )
        mic_layout.addWidget(self._mic_meter)

        # Test Mic Button & Readout
        test_mic_box = QHBoxLayout()
        self._test_mic_btn = QPushButton("🎤 Test Microphone (3s Speak Test)")
        self._test_mic_btn.setStyleSheet("font-weight: bold; background-color: #3b82f6; color: white;")
        self._test_mic_btn.clicked.connect(self._on_test_microphone)
        test_mic_box.addWidget(self._test_mic_btn)
        mic_layout.addLayout(test_mic_box)

        self._test_mic_result = QLabel("Status: Ready to test")
        self._test_mic_result.setStyleSheet("color: #94a3b8; font-size: 12px;")
        self._test_mic_result.setWordWrap(True)
        mic_layout.addWidget(self._test_mic_result)

        # Refresh devices button
        refresh_mics_btn = QPushButton("🔄 Refresh Audio Devices")
        refresh_mics_btn.clicked.connect(self._refresh_mic_devices)
        mic_layout.addWidget(refresh_mics_btn)

        mic_layout.addStretch()
        layout.addWidget(mic_grp, 1)

        # Right Box: Camera Controls & Live Preview
        cam_grp = QGroupBox("📷 Camera & Vision Controls")
        cam_layout = QVBoxLayout(cam_grp)
        cam_layout.setSpacing(12)

        # Device selection row
        cam_sel_row = QHBoxLayout()
        cam_sel_row.addWidget(QLabel("Camera Device:"))
        self._cam_combo = QComboBox()
        self._cam_combo.currentIndexChanged.connect(self._on_camera_device_changed)
        cam_sel_row.addWidget(self._cam_combo, 1)
        cam_layout.addLayout(cam_sel_row)

        # Backend selection row
        cam_backend_row = QHBoxLayout()
        cam_backend_row.addWidget(QLabel("Video System:"))
        self._cam_backend_combo = QComboBox()
        self._cam_backend_combo.addItems(["dshow (DirectShow - Standard)", "msmf (Media Foundation)", "any (Auto)"])
        self._cam_backend_combo.currentTextChanged.connect(self._on_camera_backend_changed)
        cam_backend_row.addWidget(self._cam_backend_combo, 1)
        cam_layout.addLayout(cam_backend_row)

        # Live Preview Screen
        self._cam_preview = _CameraPreviewWidget()
        cam_layout.addWidget(self._cam_preview)

        # Preview Button & Status
        preview_btns = QHBoxLayout()
        self._cam_preview_btn = QPushButton("▶ Start Camera Preview")
        self._cam_preview_btn.setStyleSheet("font-weight: bold; background-color: #6366f1; color: white;")
        self._cam_preview_btn.clicked.connect(self._toggle_camera_preview)
        preview_btns.addWidget(self._cam_preview_btn)

        rescan_cam_btn = QPushButton("🔄 Re-scan Cameras")
        rescan_cam_btn.clicked.connect(self._refresh_camera_devices)
        preview_btns.addWidget(rescan_cam_btn)
        cam_layout.addLayout(preview_btns)

        # Vision feature toggles
        self._gesture_chk = QCheckBox("Gesture Control (Move Nikki with head & hands)")
        self._gesture_chk.toggled.connect(self._on_toggle_gesture_control)
        cam_layout.addWidget(self._gesture_chk)

        self._presence_chk = QCheckBox("Presence Detection (Greet you when you sit at your PC)")
        self._presence_chk.toggled.connect(self._on_toggle_presence)
        cam_layout.addWidget(self._presence_chk)

        self._proactive_chk = QCheckBox("Proactive Screen Vision (Help analyze active work & errors)")
        self._proactive_chk.toggled.connect(self._on_toggle_proactive_vision)
        cam_layout.addWidget(self._proactive_chk)

        cam_layout.addStretch()
        layout.addWidget(cam_grp, 1)

        return tab

    # --------------------------------------------------------------------------
    # Tab 3: AI & Model Hub (Modules, Voices & LLMs)
    # --------------------------------------------------------------------------
    def _build_models_tab(self, pal: theme.Palette) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setSpacing(14)

        # Top Hero Status Card
        hero_card = QFrame()
        hero_card.setStyleSheet("background-color: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 14px;")
        hero_layout = QHBoxLayout(hero_card)
        hero_layout.setSpacing(14)

        hero_icon = QLabel("🧠")
        hero_icon.setStyleSheet("font-size: 32px; background: transparent;")
        hero_layout.addWidget(hero_icon)

        hero_text_col = QVBoxLayout()
        hero_text_col.setSpacing(2)
        hero_title = QLabel("AI Intelligence & Model Hub")
        hero_title.setStyleSheet("font-size: 16px; font-weight: 800; color: #f8fafc;")
        self._hub_overview_lbl = QLabel("Configure how Nikki thinks, speaks, and listens. Local & Cloud options supported.")
        self._hub_overview_lbl.setStyleSheet("font-size: 12px; color: #94a3b8;")
        hero_text_col.addWidget(hero_title)
        hero_text_col.addWidget(self._hub_overview_lbl)
        hero_layout.addLayout(hero_text_col, 1)

        refresh_all_btn = QPushButton("🔄 Refresh Status")
        refresh_all_btn.setStyleSheet("padding: 8px 14px; font-size: 12px;")
        refresh_all_btn.clicked.connect(self._check_all_model_statuses)
        hero_layout.addWidget(refresh_all_btn)

        content_layout.addWidget(hero_card)

        # Hardware Recommendation Banner
        hw_card = QFrame()
        hw_card.setStyleSheet("background-color: #0f172a; border: 1px solid #3b82f6; border-radius: 10px; padding: 12px;")
        hw_l = QHBoxLayout(hw_card)
        hw_icon = QLabel("💡")
        hw_icon.setStyleSheet("font-size: 22px;")
        hw_l.addWidget(hw_icon)

        hw_text_col = QVBoxLayout()
        hw_rec = ollama_manager.get_hardware_recommendation()
        hw_title = QLabel(f"Hardware Recommendation: {hw_rec['title']}")
        hw_title.setStyleSheet("font-weight: 700; color: #93c5fd; font-size: 12px;")
        hw_desc = QLabel(hw_rec["reason"])
        hw_desc.setWordWrap(True)
        hw_desc.setStyleSheet("color: #cbd5e1; font-size: 11px;")
        hw_text_col.addWidget(hw_title)
        hw_text_col.addWidget(hw_desc)
        hw_l.addLayout(hw_text_col, 1)
        content_layout.addWidget(hw_card)

        # =========================================================================
        # SECTION 1: AI BRAIN (LLM)
        # =========================================================================
        llm_grp = QGroupBox("🧠 Nikki's AI Brain (Language & Intelligence)")
        llm_layout = QVBoxLayout(llm_grp)
        llm_layout.setSpacing(12)

        llm_info = QLabel(
            "Nikki can think using a 100% private Local Model on your PC (Ollama), or ultra-fast Google Gemini Cloud."
        )
        llm_info.setStyleSheet("color: #94a3b8; font-size: 12px;")
        llm_layout.addWidget(llm_info)

        # Provider Selector
        prov_row = QHBoxLayout()
        prov_lbl = QLabel("Choose Engine:")
        prov_lbl.setStyleSheet("font-weight: 600; min-width: 110px;")
        prov_row.addWidget(prov_lbl)
        self._llm_provider_combo = QComboBox()
        self._llm_provider_combo.addItems([
            "🦙 Local Ollama (100% Free & Private on your PC)",
            "🧪 LM Studio (Local Model Server - Port 1234)",
            "✨ Google Gemini Cloud (Ultra-Fast & Free Tier)",
            "⚙️ Custom OpenAI-Compatible Local Endpoint",
            "⚡ Built-in LiteRT-LM (Gemma 4 GPU/CPU)",
        ])
        self._llm_provider_combo.currentIndexChanged.connect(self._on_llm_provider_changed)
        prov_row.addWidget(self._llm_provider_combo, 1)
        llm_layout.addLayout(prov_row)

        # Ollama Assistant Card
        self._ollama_card = QFrame()
        self._ollama_card.setStyleSheet("background-color: #0b0f19; border: 1px solid #334155; border-radius: 10px; padding: 12px;")
        ollama_card_layout = QVBoxLayout(self._ollama_card)
        ollama_card_layout.setSpacing(8)

        ollama_status_row = QHBoxLayout()
        self._ollama_status_lbl = QLabel("Ollama Service: Checking...")
        self._ollama_status_lbl.setStyleSheet("font-weight: 700; color: #f59e0b; font-size: 13px;")
        ollama_status_row.addWidget(self._ollama_status_lbl, 1)

        self._start_ollama_btn = QPushButton("▶ Start Ollama Service")
        self._start_ollama_btn.setStyleSheet("background-color: #10b981; color: white; font-weight: bold;")
        self._start_ollama_btn.setToolTip("Start the background Ollama service on your PC")
        self._start_ollama_btn.clicked.connect(self._on_start_ollama_clicked)
        ollama_status_row.addWidget(self._start_ollama_btn)

        self._download_ollama_site_btn = QPushButton("🌐 Install Ollama (Free)")
        self._download_ollama_site_btn.setToolTip("Open official Ollama download website")
        self._download_ollama_site_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://ollama.com/download")))
        ollama_status_row.addWidget(self._download_ollama_site_btn)
        ollama_card_layout.addLayout(ollama_status_row)

        # Quick 1-click model download buttons
        quick_dl_lbl = QLabel("One-Click Recommended Models for Ollama:")
        quick_dl_lbl.setStyleSheet("color: #cbd5e1; font-weight: 600; font-size: 12px;")
        ollama_card_layout.addWidget(quick_dl_lbl)

        quick_btns_layout = QHBoxLayout()
        quick_btns_layout.setSpacing(8)

        self._btn_dl_llama = QPushButton("📥 1-Click Install Llama 3.2 (3B - ~2.0 GB)")
        self._btn_dl_llama.setStyleSheet("background-color: #6366f1; color: white; font-weight: bold; padding: 7px 12px;")
        self._btn_dl_llama.setToolTip("Meta Llama 3.2 3B: Fast, smart, low memory footprint. Perfect for Nikki.")
        self._btn_dl_llama.clicked.connect(lambda: self._on_quick_download_model("llama3.2:3b"))
        quick_btns_layout.addWidget(self._btn_dl_llama)

        self._btn_dl_qwen = QPushButton("📥 Install Qwen 2.5 (3B - ~1.9 GB)")
        self._btn_dl_qwen.setStyleSheet("background-color: #334155; color: #f8fafc; font-weight: 600; padding: 7px 12px;")
        self._btn_dl_qwen.setToolTip("Qwen 2.5 3B: Excellent multilingual chat & reasoning.")
        self._btn_dl_qwen.clicked.connect(lambda: self._on_quick_download_model("qwen2.5:3b"))
        quick_btns_layout.addWidget(self._btn_dl_qwen)

        self._btn_dl_deepseek = QPushButton("📥 DeepSeek R1 (1.5B)")
        self._btn_dl_deepseek.setStyleSheet("background-color: #334155; color: #f8fafc; font-weight: 600; padding: 7px 12px;")
        self._btn_dl_deepseek.setToolTip("DeepSeek R1 1.5B: Ultra lightweight reasoning model.")
        self._btn_dl_deepseek.clicked.connect(lambda: self._on_quick_download_model("deepseek-r1:1.5b"))
        quick_btns_layout.addWidget(self._btn_dl_deepseek)

        ollama_card_layout.addLayout(quick_btns_layout)

        # Model download progress
        self._ollama_dl_progress = QProgressBar()
        self._ollama_dl_progress.setVisible(False)
        ollama_card_layout.addWidget(self._ollama_dl_progress)

        self._ollama_dl_status_lbl = QLabel("")
        self._ollama_dl_status_lbl.setStyleSheet("color: #a5b4fc; font-size: 11px;")
        self._ollama_dl_status_lbl.setVisible(False)
        ollama_card_layout.addWidget(self._ollama_dl_status_lbl)

        llm_layout.addWidget(self._ollama_card)

        # Standard Endpoint Fields
        url_row = QHBoxLayout()
        url_lbl = QLabel("API Base URL:")
        url_lbl.setStyleSheet("font-weight: 600; min-width: 110px;")
        url_row.addWidget(url_lbl)
        self._llm_url_input = QLineEdit()
        self._llm_url_input.setPlaceholderText("http://127.0.0.1:11434/v1")
        url_row.addWidget(self._llm_url_input, 1)
        llm_layout.addLayout(url_row)

        # Model Name / Tag + Auto-detect
        model_row = QHBoxLayout()
        model_lbl = QLabel("Model Tag / Name:")
        model_lbl.setStyleSheet("font-weight: 600; min-width: 110px;")
        model_row.addWidget(model_lbl)
        self._llm_model_input = QLineEdit()
        self._llm_model_input.setPlaceholderText("e.g. llama3.2:3b, qwen2.5:3b, gemini-2.5-flash")
        model_row.addWidget(self._llm_model_input, 1)

        self._detect_models_btn = QPushButton("🔍 Pick Installed Model")
        self._detect_models_btn.setToolTip("Scan local Ollama / LM Studio for installed models")
        self._detect_models_btn.clicked.connect(self._on_fetch_local_models)
        model_row.addWidget(self._detect_models_btn)
        llm_layout.addLayout(model_row)

        # API Key
        key_row = QHBoxLayout()
        key_lbl = QLabel("API Key / Password:")
        key_lbl.setStyleSheet("font-weight: 600; min-width: 110px;")
        key_row.addWidget(key_lbl)
        self._api_key_input = QLineEdit()
        self._api_key_input.setEchoMode(QLineEdit.Password)
        self._api_key_input.setPlaceholderText("API Key ('ollama' for Ollama, 'lm-studio', or Gemini API key)")
        key_row.addWidget(self._api_key_input, 1)

        self._get_key_btn = QPushButton("🔑 Get Free Gemini Key")
        self._get_key_btn.setToolTip("Open Google AI Studio to get a free Gemini API key")
        self._get_key_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://aistudio.google.com/app/apikey")))
        key_row.addWidget(self._get_key_btn)
        llm_layout.addLayout(key_row)

        # Action Buttons: Test Connection & Save
        btn_row = QHBoxLayout()
        self._test_llm_btn = QPushButton("🔗 Test Connection")
        self._test_llm_btn.setStyleSheet("background-color: #3b82f6; color: white; font-weight: bold; padding: 8px 18px;")
        self._test_llm_btn.clicked.connect(self._on_test_llm_connection)
        btn_row.addWidget(self._test_llm_btn)

        self._save_llm_btn = QPushButton("💾 Save & Apply LLM Config")
        self._save_llm_btn.setStyleSheet("background-color: #10b981; color: white; font-weight: bold; padding: 8px 18px;")
        self._save_llm_btn.clicked.connect(self._on_save_llm_config)
        btn_row.addWidget(self._save_llm_btn)
        btn_row.addStretch()
        llm_layout.addLayout(btn_row)

        # Status / Feedback label
        self._llm_feedback_lbl = QLabel("Ready to connect to local or cloud LLM")
        self._llm_feedback_lbl.setStyleSheet("color: #94a3b8; font-size: 12px; font-weight: 500;")
        llm_layout.addWidget(self._llm_feedback_lbl)

        # Built-in Server controls (compact, for LiteRT)
        local_row = QHBoxLayout()
        self._local_brain_status_lbl = QLabel("Built-in LiteRT Server: Inactive")
        self._local_brain_status_lbl.setStyleSheet("color: #64748b; font-size: 11px;")
        local_row.addWidget(self._local_brain_status_lbl, 1)

        self._toggle_local_brain_btn = QPushButton("Start LiteRT Brain")
        self._toggle_local_brain_btn.setStyleSheet("font-size: 11px; padding: 4px 10px;")
        self._toggle_local_brain_btn.clicked.connect(self._on_toggle_local_brain)
        local_row.addWidget(self._toggle_local_brain_btn)
        llm_layout.addLayout(local_row)

        content_layout.addWidget(llm_grp)

        # =========================================================================
        # SECTION 2: VOICE SYNTHESIS (TTS)
        # =========================================================================
        tts_grp = QGroupBox("🗣️ Voice Synthesis (Speech Output)")
        tts_layout = QVBoxLayout(tts_grp)
        tts_layout.setSpacing(8)

        tts_info = QLabel(
            "Nikki uses OmniVoice for natural, emotive character voice output.\n"
            "Weights are downloaded locally (~650 MB) and run entirely on your PC."
        )
        tts_info.setStyleSheet("color: #94a3b8; font-size: 12px;")
        tts_layout.addWidget(tts_info)

        tts_row = QHBoxLayout()
        self._tts_status_lbl = QLabel("Status: Checking...")
        self._tts_status_lbl.setStyleSheet("font-weight: 600;")
        tts_row.addWidget(self._tts_status_lbl, 1)

        self._tts_download_btn = QPushButton("📥 Download Voice Weights (~650 MB)")
        self._tts_download_btn.clicked.connect(self._on_download_tts)
        tts_row.addWidget(self._tts_download_btn)

        self._tts_test_btn = QPushButton("🔊 Test Voice")
        self._tts_test_btn.clicked.connect(self._on_test_voice)
        tts_row.addWidget(self._tts_test_btn)
        tts_layout.addLayout(tts_row)

        self._tts_progress = QProgressBar()
        self._tts_progress.setVisible(False)
        tts_layout.addWidget(self._tts_progress)
        content_layout.addWidget(tts_grp)

        # =========================================================================
        # SECTION 3: SPEECH RECOGNITION (STT)
        # =========================================================================
        stt_grp = QGroupBox("👂 Offline Speech Recognition (Whisper STT)")
        stt_layout = QVBoxLayout(stt_grp)
        stt_layout.setSpacing(8)

        stt_info = QLabel(
            "Faster-Whisper runs on-device without sending your voice to external servers.\n"
            f"Configured model size: {config.STT_MODEL} (Base ~150 MB, Small ~480 MB)."
        )
        stt_info.setStyleSheet("color: #94a3b8; font-size: 12px;")
        stt_layout.addWidget(stt_info)

        stt_row = QHBoxLayout()
        self._stt_status_lbl = QLabel("Status: Checking...")
        self._stt_status_lbl.setStyleSheet("font-weight: 600;")
        stt_row.addWidget(self._stt_status_lbl, 1)

        self._stt_download_btn = QPushButton("📥 Warmup / Download Whisper")
        self._stt_download_btn.clicked.connect(self._on_download_stt)
        stt_row.addWidget(self._stt_download_btn)
        stt_layout.addLayout(stt_row)

        self._stt_progress = QProgressBar()
        self._stt_progress.setVisible(False)
        stt_layout.addWidget(self._stt_progress)
        content_layout.addWidget(stt_grp)

        # =========================================================================
        # SECTION 4: MACHINE LEARNING LIBRARIES
        # =========================================================================
        deps_grp = QGroupBox("📦 Machine Learning Packages & Libraries")
        deps_layout = QVBoxLayout(deps_grp)
        deps_layout.setSpacing(8)

        deps_info = QLabel(
            "Nikki can download and update missing ML libraries (PyTorch, CTranslate2, MediaPipe) "
            "directly inside the app without using terminal commands."
        )
        deps_info.setStyleSheet("color: #94a3b8; font-size: 12px;")
        deps_layout.addWidget(deps_info)

        deps_btn_row = QHBoxLayout()
        self._deps_status_lbl = QLabel("Status: Ready")
        deps_btn_row.addWidget(self._deps_status_lbl, 1)

        install_deps_btn = QPushButton("⚡ Install / Update AI Libraries")
        install_deps_btn.setStyleSheet("background-color: #6366f1; color: white; font-weight: bold;")
        install_deps_btn.clicked.connect(self._on_run_bootstrapper)
        deps_btn_row.addWidget(install_deps_btn)
        deps_layout.addLayout(deps_btn_row)

        self._deps_progress = QProgressBar()
        self._deps_progress.setVisible(False)
        deps_layout.addWidget(self._deps_progress)

        content_layout.addWidget(deps_grp)
        content_layout.addStretch()

        scroll.setWidget(content)
        layout.addWidget(scroll)
        return tab

    # --------------------------------------------------------------------------
    # Tab 4: Settings
    # --------------------------------------------------------------------------
    def _build_settings_tab(self, pal: theme.Palette) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(14)

        grp_profile = QGroupBox("User Profile & Location")
        prof_layout = QGridLayout(grp_profile)
        prof_layout.setSpacing(10)

        prof_layout.addWidget(QLabel("Your Name / Nickname:"), 0, 0)
        self._user_name_input = QLineEdit()
        self._user_name_input.setText(config.OWNER_NAME)
        prof_layout.addWidget(self._user_name_input, 0, 1)

        prof_layout.addWidget(QLabel("Home City (Weather):"), 1, 0)
        self._city_input = QLineEdit()
        self._city_input.setText(os.getenv("NIKKI_HOME_LOCATION", "New York"))
        prof_layout.addWidget(self._city_input, 1, 1)

        save_prof_btn = QPushButton("Save Profile")
        save_prof_btn.setStyleSheet("background-color: #6366f1; color: white; font-weight: bold;")
        save_prof_btn.clicked.connect(self._on_save_profile)
        prof_layout.addWidget(save_prof_btn, 2, 1, Qt.AlignRight)

        layout.addWidget(grp_profile)

        # Windows OS Permissions Group
        from nikki.core import permissions as perms_mod
        grp_perms = QGroupBox("🛡️ Windows OS Access & Permissions")
        perms_layout = QVBoxLayout(grp_perms)
        perms_layout.setSpacing(8)

        perms_info = QLabel("Configure what Nikki is allowed to access and automate on this PC:")
        perms_info.setStyleSheet("color: #94a3b8; font-size: 12px;")
        perms_layout.addWidget(perms_info)

        self._perm_chks: dict[str, QCheckBox] = {}
        current_perms = perms_mod.get_all_permissions()
        for p_key, p_meta in perms_mod.PERMISSION_METADATA.items():
            chk = QCheckBox(f"{p_meta['icon']} {p_meta['title']}")
            chk.setChecked(current_perms.get(p_key, False))
            chk.setToolTip(p_meta['description'])
            chk.toggled.connect(lambda val, k=p_key: perms_mod.set_permission(k, val))
            self._perm_chks[p_key] = chk
            perms_layout.addWidget(chk)

        perm_btn_row = QHBoxLayout()
        manage_perms_btn = QPushButton("Open Permissions Wizard...")
        manage_perms_btn.clicked.connect(self._on_open_permissions_dialog)
        perm_btn_row.addWidget(manage_perms_btn)
        perm_btn_row.addStretch()
        perms_layout.addLayout(perm_btn_row)

        layout.addWidget(grp_perms)

        grp_app = QGroupBox("Application Preferences")
        app_layout = QVBoxLayout(grp_app)
        app_layout.setSpacing(10)

        self._tray_close_chk = QCheckBox("Closing this window keeps Nikki running in the background")
        self._tray_close_chk.setChecked(True)
        app_layout.addWidget(self._tray_close_chk)

        # Open logs folder
        log_row = QHBoxLayout()
        open_logs_btn = QPushButton("📂 Open Logs & Data Folder")
        open_logs_btn.clicked.connect(self._on_open_logs)
        log_row.addWidget(open_logs_btn)
        log_row.addStretch()
        app_layout.addLayout(log_row)

        # Full Shutdown / Quit button
        quit_row = QHBoxLayout()
        full_quit_btn = QPushButton("🛑 Shut Down / Exit Nikki Completely")
        full_quit_btn.setStyleSheet(
            "QPushButton { background-color: #ef4444; color: white; font-weight: bold; padding: 8px 16px; border-radius: 8px; }"
            "QPushButton:hover { background-color: #dc2626; }"
        )
        full_quit_btn.clicked.connect(self._on_quit_app)
        quit_row.addWidget(full_quit_btn)
        quit_row.addStretch()
        app_layout.addLayout(quit_row)

        layout.addWidget(grp_app)
        layout.addStretch()

        return tab

    # --------------------------------------------------------------------------
    # Tab 5: How to Use & Guide (For Normal / Non-Tech Users)
    # --------------------------------------------------------------------------
    def _build_guide_tab(self, pal: theme.Palette) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(14)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setSpacing(16)

        # Welcome Card with Setup Wizard Trigger
        welcome_frame = QFrame()
        welcome_frame.setStyleSheet("background-color: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 16px;")
        welcome_layout = QVBoxLayout(welcome_frame)
        welcome_layout.setSpacing(8)

        welcome_title_row = QHBoxLayout()
        welcome_title = QLabel("👋 Welcome to Nikki! Your AI Companion & Assistant")
        welcome_title.setStyleSheet("font-size: 18px; font-weight: 800; color: #a5b4fc;")
        welcome_title_row.addWidget(welcome_title)
        welcome_title_row.addStretch()

        launch_tour_btn = QPushButton("🚀 Run 60s Setup Walkthrough")
        launch_tour_btn.setStyleSheet("background-color: #6366f1; color: white; font-weight: bold; padding: 6px 14px;")
        launch_tour_btn.clicked.connect(self._run_setup_wizard)
        welcome_title_row.addWidget(launch_tour_btn)
        welcome_layout.addLayout(welcome_title_row)

        welcome_desc = QLabel(
            "Nikki lives on your desktop as an autonomous character. "
            "She talks naturally by voice, inspects your screen, helps with PC tasks, "
            "plays music, sets reminders, and keeps you company throughout your day.\n\n"
            "This guide makes everything easy to explore—no technical expertise required!"
        )
        welcome_desc.setWordWrap(True)
        welcome_desc.setStyleSheet("color: #cbd5e1; font-size: 13px; line-height: 1.5;")
        welcome_layout.addWidget(welcome_desc)
        content_layout.addWidget(welcome_frame)

        # 3-Step Setup Checklist for Non-Tech Users
        setup_box = QGroupBox("📋 3-Step Quick Setup Checklist")
        setup_layout = QVBoxLayout(setup_box)
        setup_layout.setSpacing(12)

        # Step 1: Voice & Ears
        step1_frame = QFrame()
        step1_frame.setStyleSheet("background-color: #0b0f19; border: 1px solid #334155; border-radius: 8px; padding: 10px;")
        step1_layout = QHBoxLayout(step1_frame)
        step1_icon = QLabel("👂 & 🗣️")
        step1_icon.setStyleSheet("font-size: 24px;")
        step1_layout.addWidget(step1_icon)

        step1_text = QVBoxLayout()
        step1_title = QLabel("Step 1: Hearing & Voice Check")
        step1_title.setStyleSheet("font-weight: 700; color: #f8fafc; font-size: 13px;")
        step1_desc = QLabel("Ensure your microphone is selected and Nikki's voice is downloaded.")
        step1_desc.setStyleSheet("color: #94a3b8; font-size: 12px;")
        step1_text.addWidget(step1_title)
        step1_text.addWidget(step1_desc)
        step1_layout.addLayout(step1_text, 1)

        test_both_btn = QPushButton("🔊 Test Voice Now")
        test_both_btn.clicked.connect(self._on_test_voice)
        step1_layout.addWidget(test_both_btn)
        setup_layout.addWidget(step1_frame)

        # Step 2: AI Brain
        step2_frame = QFrame()
        step2_frame.setStyleSheet("background-color: #0b0f19; border: 1px solid #334155; border-radius: 8px; padding: 10px;")
        step2_layout = QHBoxLayout(step2_frame)
        step2_icon = QLabel("🧠")
        step2_icon.setStyleSheet("font-size: 24px;")
        step2_layout.addWidget(step2_icon)

        step2_text = QVBoxLayout()
        step2_title = QLabel("Step 2: Connect Nikki's AI Brain")
        step2_title.setStyleSheet("font-weight: 700; color: #f8fafc; font-size: 13px;")
        step2_desc = QLabel("Choose either 100% Free Local Ollama (Private on your PC) or Google Gemini Cloud.")
        step2_desc.setStyleSheet("color: #94a3b8; font-size: 12px;")
        step2_text.addWidget(step2_title)
        step2_text.addWidget(step2_desc)
        step2_layout.addLayout(step2_text, 1)

        goto_brain_btn = QPushButton("Open AI Brain Tab ➜")
        goto_brain_btn.setStyleSheet("background-color: #6366f1; color: white; font-weight: bold;")
        goto_brain_btn.clicked.connect(lambda: self.tabs.setCurrentIndex(2))
        step2_layout.addWidget(goto_brain_btn)
        setup_layout.addWidget(step2_frame)

        # Step 3: Personalization
        step3_frame = QFrame()
        step3_frame.setStyleSheet("background-color: #0b0f19; border: 1px solid #334155; border-radius: 8px; padding: 10px;")
        step3_layout = QHBoxLayout(step3_frame)
        step3_icon = QLabel("👤")
        step3_icon.setStyleSheet("font-size: 24px;")
        step3_layout.addWidget(step3_icon)

        step3_text = QVBoxLayout()
        step3_title = QLabel("Step 3: Tell Nikki Your Name & Location")
        step3_title.setStyleSheet("font-weight: 700; color: #f8fafc; font-size: 13px;")
        step3_desc = QLabel("Personalize what Nikki calls you and set your city for accurate weather.")
        step3_desc.setStyleSheet("color: #94a3b8; font-size: 12px;")
        step3_text.addWidget(step3_title)
        step3_text.addWidget(step3_desc)
        step3_layout.addLayout(step3_text, 1)

        goto_settings_btn = QPushButton("Open Settings ➜")
        goto_settings_btn.clicked.connect(lambda: self.tabs.setCurrentIndex(3))
        step3_layout.addWidget(goto_settings_btn)
        setup_layout.addWidget(step3_frame)

        content_layout.addWidget(setup_box)

        # Interactive "Things You Can Ask Nikki" Showcase
        examples_box = QGroupBox("💡 What Can You Say or Ask Nikki? (Click to Try)")
        examples_layout = QGridLayout(examples_box)
        examples_layout.setSpacing(12)

        cards_data = [
            ("🖥️ Screen Vision", "Look at my screen and tell me what you see", "Nikki inspects your desktop, active window, tabs, and terminal buffer."),
            ("⚡ PC Speed & Health", "Check my CPU load, RAM usage, and battery", "Instant report on how fast your computer is running."),
            ("🪟 Windows Automation (MCP)", "Check my WiFi status and ping google.com", "Local MCP tools to test network, search files, and diagnose Windows."),
            ("📁 Folder Organizer", "Organize my Downloads folder", "Automatically organizes downloaded files into categorized folders with confirmation."),
            ("🌤️ Live Weather", "What's the weather today?", "Live forecast for your home city."),
            ("🎵 Play Music", "Play chill lo-fi study beats on YouTube", "Hands-free music streaming right from your desktop."),
            ("⏰ Countdown Timer", "Set a timer for 15 minutes", "Nikki keeps track and speaks aloud when time is up."),
            ("🪑 3D Animations", "Sit down in your chair", "Ask Nikki to sit, stand, check her phone, or play with her ball."),
            ("😂 Joke & Fun", "Tell me a funny joke", "Casual witty banter and lighthearted company."),
            ("💼 Mock Interview", "Let's do a practice interview for a software job", "Interactive question & answer session with feedback."),
        ]

        for i, (title, prompt, note) in enumerate(cards_data):
            row = i // 2
            col = i % 2
            card = QFrame()
            card.setStyleSheet("background-color: #0b0f19; border: 1px solid #334155; border-radius: 10px; padding: 12px;")
            card_l = QVBoxLayout(card)
            card_l.setSpacing(6)

            c_title = QLabel(title)
            c_title.setStyleSheet("font-weight: 700; color: #a5b4fc; font-size: 13px;")
            card_l.addWidget(c_title)

            c_prompt = QLabel(f"🗣️ \"{prompt}\"")
            c_prompt.setWordWrap(True)
            c_prompt.setStyleSheet("color: #f8fafc; font-style: italic; font-size: 12px;")
            card_l.addWidget(c_prompt)

            c_note = QLabel(note)
            c_note.setWordWrap(True)
            c_note.setStyleSheet("color: #94a3b8; font-size: 11px;")
            card_l.addWidget(c_note)

            try_btn = QPushButton("Try Asking Nikki ➤")
            try_btn.setStyleSheet(
                "QPushButton { background-color: #334155; color: #cbd5e1; font-size: 11px; padding: 5px 10px; }"
                "QPushButton:hover { background-color: #6366f1; color: white; }"
            )
            try_btn.clicked.connect(lambda _=False, p=prompt: self._execute_guide_prompt(p))
            card_l.addWidget(try_btn, 0, Qt.AlignRight)

            examples_layout.addWidget(card, row, col)

        content_layout.addWidget(examples_box)
        content_layout.addStretch()

        scroll.setWidget(content)
        layout.addWidget(scroll)
        return tab

    def _run_setup_wizard(self) -> None:
        dlg = InteractiveSetupWizard(self)
        dlg.exec()
        self._check_all_model_statuses()

    def _execute_guide_prompt(self, prompt: str) -> None:
        self.tabs.setCurrentIndex(0)  # Switch to Assistant & Chat tab
        self._send_user_message(prompt)

    # --------------------------------------------------------------------------
    # Signals & State Sync
    # --------------------------------------------------------------------------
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

        # Ollama signals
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
            if hasattr(st, "appearance"):
                app = st.appearance
                idx = self._model_combo.findText(app.avatar_3d_model, Qt.MatchContains)
                if idx >= 0:
                    self._model_combo.setCurrentIndex(idx)
                s_idx = self._skin_combo.findText(app.skin_name)
                if s_idx >= 0:
                    self._skin_combo.setCurrentIndex(s_idx)
                self._scale_slider.setValue(int(app.size_scale * 100))
                self._scale_lbl.setText(f"{app.size_scale:.1f}x")

            # Check gesture status
            if hasattr(st, "gestures"):
                self._gesture_chk.setChecked(st.gestures.running)

        # Populate LLM configuration
        current_url = os.getenv("NIKKI_LLM_BASE_URL", "")
        current_model = os.getenv("NIKKI_LLM_MODEL", "")
        current_key = keystore.get_secret("NIKKI_LLM_API_KEY") or os.getenv("NIKKI_LLM_API_KEY", "")
        current_backend = os.getenv("NIKKI_LLM_BACKEND", "cloud").strip().lower()

        if "11434" in current_url or "ollama" in current_url.lower():
            self._llm_provider_combo.setCurrentIndex(0)
        elif "1234" in current_url:
            self._llm_provider_combo.setCurrentIndex(1)
        elif current_backend == "local":
            self._llm_provider_combo.setCurrentIndex(4)
        elif current_url and "googleapis.com" not in current_url:
            self._llm_provider_combo.setCurrentIndex(3)
        else:
            self._llm_provider_combo.setCurrentIndex(2)

        self._llm_url_input.setText(current_url or "http://127.0.0.1:11434/v1")
        self._llm_model_input.setText(current_model or "llama3.2:3b")
        if current_key:
            self._api_key_input.setText(current_key)

        # Update initial model readiness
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
        if role == "user":
            html = (
                f"<div style='margin: 8px 0; text-align: right;'>"
                f"<span style='background-color: #1e293b; color: #93c5fd; padding: 6px 12px; border-radius: 12px; border: 1px solid #3b82f6; display: inline-block; max-width: 80%;'>"
                f"<b>You:</b> {text}</span></div>"
            )
        else:
            self._last_spoken_text = text
            html = (
                f"<div style='margin: 8px 0; text-align: left;'>"
                f"<span style='background-color: #1e1b4b; color: #c4b5fd; padding: 6px 12px; border-radius: 12px; border: 1px solid #6366f1; display: inline-block; max-width: 80%;'>"
                f"<b>✨ Nikki:</b> {text}</span></div>"
            )
        self._chat_history.append(html)

    # --------------------------------------------------------------------------
    # Avatar Visibility & Actions
    # --------------------------------------------------------------------------
    def _toggle_avatar_visibility(self) -> None:
        if self._bubble is None:
            return
        is_visible = self._bubble.isVisible()
        new_visible = not is_visible
        self._bubble.set_avatar_visible(new_visible)
        if new_visible:
            self._avatar_toggle_btn.setText("👁️ Hide Desktop Avatar")
            self._avatar_info_lbl.setText("Desktop Avatar: Visible")
            self._avatar_info_lbl.setStyleSheet("font-weight: 700; color: #10b981;")
        else:
            self._avatar_toggle_btn.setText("👁️ Show Desktop Avatar")
            self._avatar_info_lbl.setText("Desktop Avatar: Hidden (App-only mode)")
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

    def _trigger_companion_mode(self, mode: str) -> None:
        bubble = self._find_bubble()
        if bubble is not None and hasattr(bubble, "_on_companion_request"):
            bubble._on_companion_request(mode=mode)
        elif self._worker is not None and hasattr(self._worker, "bus"):
            self._worker.bus.publish("companion_request", mode=mode)
        self._update_action_status_ui(mode)

    def _update_action_status_ui(self, mode: str) -> None:
        titles = {
            "sit": ("🪑 Sitting in Chair", "#f59e0b"),
            "sit_chair": ("🪑 Sitting in Chair", "#f59e0b"),
            "stand": ("🧍 Standing (Idle)", "#10b981"),
            "stand_up": ("🧍 Standing (Idle)", "#10b981"),
            "phone": ("📱 Checking Phone", "#a855f7"),
            "check_phone": ("📱 Checking Phone", "#a855f7"),
            "ball": ("⚽ Playing with Ball", "#3b82f6"),
            "play_ball": ("⚽ Playing with Ball", "#3b82f6"),
        }
        info = titles.get(mode, (f"Action: {mode}", "#38bdf8"))
        if hasattr(self, "_action_status_lbl"):
            self._action_status_lbl.setText(f"Active Action: {info[0]}")
            self._action_status_lbl.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {info[1]}; padding-top: 4px;")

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

    def _on_change_3d_model(self, text: str) -> None:
        from nikki.avatar.avatar_3d import canonical_model
        raw = text.split()[0].lower()
        model_name = canonical_model(raw)
        if self._worker and hasattr(self._worker.state, "appearance"):
            app = self._worker.state.appearance
            app.set_avatar_3d_model(model_name)
            app.set_avatar_mode("3d")
            app.save()
            if self._bubble:
                self._bubble._apply_avatar_mode()

    def _on_change_skin(self, skin: str) -> None:
        if self._worker and hasattr(self._worker.state, "appearance"):
            self._worker.state.appearance.skin_name = skin
            self._worker.state.appearance.save()
            if self._bubble:
                self._bubble._apply_avatar_mode()

    def _on_scale_slider_changed(self, value: int) -> None:
        scale = value / 100.0
        self._scale_lbl.setText(f"{scale:.1f}x")
        if self._worker and hasattr(self._worker.state, "appearance"):
            app_state = self._worker.state.appearance
            if hasattr(app_state, "set_custom_size"):
                app_state.set_custom_size(scale)
            else:
                app_state.size_scale = scale
            if self._bubble:
                self._bubble._apply_avatar_mode()

    def _on_toggle_mute(self, checked: bool) -> None:
        if self._worker:
            self._worker.state.muted = checked

    def _on_toggle_conv_mode(self, checked: bool) -> None:
        if self._worker:
            self._worker.conversation_mode = checked

    # --------------------------------------------------------------------------
    # Hardware: Microphone
    # --------------------------------------------------------------------------
    def _refresh_mic_devices(self) -> None:
        self._mic_combo.blockSignals(True)
        self._mic_combo.clear()
        self._mic_combo.addItem("Default System Microphone", -1)
        mics = stt.list_microphones()
        for idx, name in mics:
            self._mic_combo.addItem(f"{idx}: {name}", idx)
        self._mic_combo.blockSignals(False)

    def _on_mic_device_changed(self, index: int) -> None:
        dev_idx = self._mic_combo.currentData()
        stt.set_microphone_device(dev_idx if dev_idx != -1 else None)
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
        if index == 1:  # Devices & Hardware tab
            self._start_mic_monitoring()
        else:
            if not hasattr(self, "_test_mic_btn") or self._test_mic_btn.isEnabled():
                self._stop_mic_monitoring()
        if index == 2:  # AI & Model Hub tab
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

    # --------------------------------------------------------------------------
    # Hardware: Camera
    # --------------------------------------------------------------------------
    def _refresh_camera_devices(self) -> None:
        self._cam_combo.blockSignals(True)
        self._cam_combo.clear()
        cams = camera.list_available_cameras()
        if not cams:
            self._cam_combo.addItem("No Camera Found (Index 0 fallback)", 0)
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
        self._cam_timer.start(33)  # ~30 FPS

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

    # --------------------------------------------------------------------------
    # AI & Model Hub & Ollama Engine
    # --------------------------------------------------------------------------
    def _check_ollama_status_bg(self) -> None:
        def _check():
            running = ollama_manager.is_running()
            installed = ollama_manager.is_installed()
            models = []
            if running:
                models = ollama_manager.list_models()
                msg = f"● Ollama is Running & Healthy ({len(models)} model(s) installed)"
            elif installed:
                msg = "⚠️ Ollama is Installed on PC, but Service is Stopped"
            else:
                msg = "○ Ollama is Not Installed on this PC"
            self.ollama_status_checked.emit(running, msg, models)

        threading.Thread(target=_check, daemon=True).start()

    def _on_ollama_status_updated(self, running: bool, msg: str, models: list) -> None:
        if hasattr(self, "_ollama_status_lbl"):
            self._ollama_status_lbl.setText(msg)
            if running:
                self._ollama_status_lbl.setStyleSheet("font-weight: 700; color: #10b981; font-size: 13px;")
                self._start_ollama_btn.setText("✓ Ollama Active")
                self._start_ollama_btn.setEnabled(False)
                self._start_ollama_btn.setStyleSheet("background-color: #1e293b; color: #10b981; font-weight: bold;")
                self._download_ollama_site_btn.setVisible(False)
            elif "Installed" in msg:
                self._ollama_status_lbl.setStyleSheet("font-weight: 700; color: #f59e0b; font-size: 13px;")
                self._start_ollama_btn.setText("▶ Start Ollama Service")
                self._start_ollama_btn.setEnabled(True)
                self._start_ollama_btn.setStyleSheet("background-color: #10b981; color: white; font-weight: bold;")
                self._download_ollama_site_btn.setVisible(False)
            else:
                self._ollama_status_lbl.setStyleSheet("font-weight: 700; color: #94a3b8; font-size: 13px;")
                self._start_ollama_btn.setVisible(False)
                self._download_ollama_site_btn.setVisible(True)

    def _on_start_ollama_clicked(self) -> None:
        self._start_ollama_btn.setEnabled(False)
        self._start_ollama_btn.setText("Starting...")
        self._ollama_status_lbl.setText("Starting Ollama background service...")
        self._ollama_status_lbl.setStyleSheet("color: #3b82f6; font-weight: bold;")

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
            self._start_ollama_btn.setText("▶ Retry Start Ollama")

    def _on_quick_download_model(self, model_tag: str) -> None:
        if not ollama_manager.is_running():
            ok, msg = ollama_manager.start_ollama()
            if not ok:
                QMessageBox.warning(
                    self,
                    "Ollama Not Running",
                    f"Please make sure Ollama is installed and running first!\n\n{msg}",
                )
                return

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

            ok, msg = ollama_manager.pull_model(model_tag, progress_cb=_cb)
            self.ollama_pull_finished.emit(ok, f"{model_tag}: {msg}")

        threading.Thread(target=_do_pull, daemon=True).start()

    def _on_ollama_pull_progress(self, pct: int, status_text: str) -> None:
        self._ollama_dl_progress.setValue(pct)
        self._ollama_dl_status_lbl.setText(status_text)

    def _on_ollama_pull_finished(self, ok: bool, msg: str) -> None:
        self._btn_dl_llama.setEnabled(True)
        self._btn_dl_qwen.setEnabled(True)
        self._btn_dl_deepseek.setEnabled(True)
        self._ollama_dl_progress.setVisible(False)
        self._ollama_dl_status_lbl.setVisible(False)

        if ok:
            tag = msg.split(":")[0].strip()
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
        # TTS check
        try:
            from nikki.interaction import tts as tts_mod
            voice_avail = tts_mod.voice_available()
            has_prompt = (config.DATA_DIR / "nikki_voice_prompt.pt").is_file()
            import huggingface_hub
            cached_weights = huggingface_hub.try_to_load_from_cache("k2-fsa/OmniVoice", "model.safetensors")
            if cached_weights is not None or (voice_avail and has_prompt):
                self._tts_status_lbl.setText("✓ Voice Synthesis Ready (OmniVoice active)")
                self._tts_status_lbl.setStyleSheet("color: #10b981; font-weight: 600;")
            elif voice_avail:
                self._tts_status_lbl.setText("✓ Voice Synthesis Ready (Active)")
                self._tts_status_lbl.setStyleSheet("color: #10b981; font-weight: 600;")
            else:
                self._tts_status_lbl.setText("Missing model weights (~650 MB)")
                self._tts_status_lbl.setStyleSheet("color: #f59e0b; font-weight: 600;")
        except Exception:
            self._tts_status_lbl.setText("Not downloaded / Offline fallback")

        # STT check
        try:
            import huggingface_hub
            stt_cached = (
                huggingface_hub.try_to_load_from_cache(f"Systran/faster-whisper-{config.STT_MODEL}", "model.bin")
                or huggingface_hub.try_to_load_from_cache("Systran/faster-whisper-small.en", "model.bin")
                or huggingface_hub.try_to_load_from_cache("Systran/faster-whisper-tiny.en", "model.bin")
            )
            is_ready = stt.ready() or stt_cached is not None
            if is_ready:
                self._stt_status_lbl.setText(f"✓ Speech Recognition Ready ({config.STT_MODEL})")
                self._stt_status_lbl.setStyleSheet("color: #10b981; font-weight: 600;")
            else:
                self._stt_status_lbl.setText("Model downloading or uninitialized")
                self._stt_status_lbl.setStyleSheet("color: #f59e0b; font-weight: 600;")
        except Exception:
            self._stt_status_lbl.setText("Offline")

        # Local LiteRT Brain check
        from nikki.ai import local_brain
        if local_brain.ready():
            self._local_brain_status_lbl.setText("✓ LiteRT Server Running (Port 9379)")
            self._local_brain_status_lbl.setStyleSheet("color: #10b981; font-weight: 600;")
            self._toggle_local_brain_btn.setText("Stop LiteRT Brain")
        else:
            self._local_brain_status_lbl.setText("Built-in LiteRT Server: Inactive")
            self._local_brain_status_lbl.setStyleSheet("color: #64748b;")
            self._toggle_local_brain_btn.setText("Start LiteRT Brain")

        # Overall AI Brain Status Check
        from nikki.ai import llm
        cur_url = os.getenv("NIKKI_LLM_BASE_URL", "")
        cur_model = os.getenv("NIKKI_LLM_MODEL", "")

        if ollama_manager.is_running() and ("11434" in cur_url or not cur_url):
            self._brain_status_lbl.setText(f"🧠 AI Brain: Local Ollama ({cur_model or 'Connected'})")
            self._brain_status_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #10b981;")
            self._hub_overview_lbl.setText(f"● Connected to Local Ollama ({cur_model or 'llama3.2'}). 100% private.")
            self._hub_overview_lbl.setStyleSheet("font-size: 12px; color: #10b981; font-weight: 600;")
            if hasattr(self, "_header_brain_pill"):
                self._header_brain_pill.setText(f"🧠 Local: {cur_model or 'llama3.2'}")
                self._header_brain_pill.setStyleSheet("QPushButton { background: #064e3b; color: #6ee7b7; font-size: 11px; font-weight: 700; padding: 2px 10px; border-radius: 12px; border: 1px solid #10b981; }")
        elif local_brain.ready():
            self._brain_status_lbl.setText("🧠 AI Brain: Local LiteRT (Gemma Active)")
            self._brain_status_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #10b981;")
            self._hub_overview_lbl.setText("● Connected to LiteRT On-Device Brain.")
            self._hub_overview_lbl.setStyleSheet("font-size: 12px; color: #10b981; font-weight: 600;")
            if hasattr(self, "_header_brain_pill"):
                self._header_brain_pill.setText("🧠 LiteRT (Gemma)")
                self._header_brain_pill.setStyleSheet("QPushButton { background: #064e3b; color: #6ee7b7; font-size: 11px; font-weight: 700; padding: 2px 10px; border-radius: 12px; border: 1px solid #10b981; }")
        elif llm.available():
            self._brain_status_lbl.setText("🧠 AI Brain: Cloud API Active")
            self._brain_status_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #38bdf8;")
            self._hub_overview_lbl.setText("● Connected to Cloud LLM API.")
            self._hub_overview_lbl.setStyleSheet("font-size: 12px; color: #38bdf8; font-weight: 600;")
            if hasattr(self, "_header_brain_pill"):
                self._header_brain_pill.setText("🧠 Cloud API")
                self._header_brain_pill.setStyleSheet("QPushButton { background: #0c4a6e; color: #7dd3fc; font-size: 11px; font-weight: 700; padding: 2px 10px; border-radius: 12px; border: 1px solid #0284c7; }")
        else:
            self._brain_status_lbl.setText("🧠 AI Brain: Offline (Click to Setup)")
            self._brain_status_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #f59e0b;")
            self._hub_overview_lbl.setText("⚠️ AI Brain Offline. Please start Ollama or configure an API key below.")
            self._hub_overview_lbl.setStyleSheet("font-size: 12px; color: #f59e0b; font-weight: 600;")
            if hasattr(self, "_header_brain_pill"):
                self._header_brain_pill.setText("⚠️ Brain Offline")
                self._header_brain_pill.setStyleSheet("QPushButton { background: #451a03; color: #fcd34d; font-size: 11px; font-weight: 700; padding: 2px 10px; border-radius: 12px; border: 1px solid #f59e0b; }")

    def _on_download_tts(self) -> None:
        self._tts_download_btn.setEnabled(False)
        self._tts_progress.setVisible(True)
        self._tts_progress.setValue(10)
        self._tts_status_lbl.setText("Downloading voice weights (~650 MB)...")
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
        self._stt_status_lbl.setText(f"Loading/Downloading Whisper ({config.STT_MODEL})...")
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
        if index == 0:  # Ollama
            self._llm_url_input.setText("http://127.0.0.1:11434/v1")
            cur = self._llm_model_input.text().strip()
            if not cur or "gemini" in cur:
                self._llm_model_input.setText("llama3.2:3b")
            self._api_key_input.setText("ollama")
            self._llm_feedback_lbl.setText("Preset: Local Ollama. 100% private. Click 'Start Ollama' if stopped.")
            self._llm_feedback_lbl.setStyleSheet("color: #3b82f6; font-size: 12px;")
            self._ollama_card.setVisible(True)
            self._get_key_btn.setVisible(False)
        elif index == 1:  # LM Studio
            self._llm_url_input.setText("http://127.0.0.1:1234/v1")
            cur = self._llm_model_input.text().strip()
            if not cur or "gemini" in cur:
                self._llm_model_input.setText("local-model")
            self._api_key_input.setText("lm-studio")
            self._llm_feedback_lbl.setText("Preset: LM Studio. Start server in LM Studio on port 1234.")
            self._llm_feedback_lbl.setStyleSheet("color: #3b82f6; font-size: 12px;")
            self._ollama_card.setVisible(False)
            self._get_key_btn.setVisible(False)
        elif index == 2:  # Google Gemini
            self._llm_url_input.setText("https://generativelanguage.googleapis.com/v1beta/openai")
            self._llm_model_input.setText("gemini-2.5-flash")
            saved_key = keystore.get_secret("NIKKI_LLM_API_KEY") or ""
            self._api_key_input.setText(saved_key if saved_key not in ("ollama", "lm-studio", "local") else "")
            self._llm_feedback_lbl.setText("Preset: Google Gemini Cloud. Enter your Gemini API key.")
            self._llm_feedback_lbl.setStyleSheet("color: #3b82f6; font-size: 12px;")
            self._ollama_card.setVisible(False)
            self._get_key_btn.setVisible(True)
        elif index == 3:  # Custom
            self._llm_feedback_lbl.setText("Custom OpenAI-compatible endpoint. Enter URL, model tag, and key.")
            self._llm_feedback_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
            self._ollama_card.setVisible(False)
            self._get_key_btn.setVisible(False)
        elif index == 4:  # Built-in LiteRT
            self._llm_url_input.setText("http://127.0.0.1:9379/v1")
            self._llm_model_input.setText("gemma4-e2b")
            self._api_key_input.setText("local")
            self._llm_feedback_lbl.setText("Built-in on-device brain. Click 'Start LiteRT Brain' below to spin up.")
            self._llm_feedback_lbl.setStyleSheet("color: #3b82f6; font-size: 12px;")
            self._ollama_card.setVisible(False)
            self._get_key_btn.setVisible(False)

    def _on_fetch_local_models(self) -> None:
        url = self._llm_url_input.text().strip()
        self._llm_feedback_lbl.setText("Scanning for installed models...")
        self._llm_feedback_lbl.setStyleSheet("color: #3b82f6; font-size: 12px;")

        def _do_fetch():
            models = []
            try:
                import requests
                # 1. Try Ollama native tags endpoint
                clean_host = url.replace("/v1", "").rstrip("/")
                try:
                    r = requests.get(f"{clean_host}/api/tags", timeout=2.5)
                    if r.status_code == 200:
                        data = r.json()
                        models = [m["name"] for m in data.get("models", [])]
                except Exception:
                    pass

                # 2. Try standard OpenAI /v1/models endpoint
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
                        msg = "✓ Connected to LLM endpoint successfully!"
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

    def _on_save_llm_config(self) -> None:
        url = self._llm_url_input.text().strip()
        model = self._llm_model_input.text().strip()
        key = self._api_key_input.text().strip()
        prov_idx = self._llm_provider_combo.currentIndex()
        backend = "local" if prov_idx == 4 else "cloud"

        if url:
            os.environ["NIKKI_LLM_BASE_URL"] = url
        if model:
            os.environ["NIKKI_LLM_MODEL"] = model
        os.environ["NIKKI_LLM_BACKEND"] = backend
        if key:
            os.environ["NIKKI_LLM_API_KEY"] = key
            keystore.set_secret("NIKKI_LLM_API_KEY", key)

        try:
            from nikki.core.env_file import update_env
            updates = {
                "NIKKI_LLM_BASE_URL": url,
                "NIKKI_LLM_MODEL": model,
                "NIKKI_LLM_BACKEND": backend,
            }
            update_env(keystore.ENV_PATH, updates)
        except Exception:
            pass

        self._llm_feedback_lbl.setText("✓ Configuration saved and applied!")
        self._llm_feedback_lbl.setStyleSheet("color: #10b981; font-weight: bold; font-size: 12px;")
        self._check_all_model_statuses()
        QMessageBox.information(
            self,
            "LLM Settings Saved",
            f"AI Brain configuration has been saved and applied!\n\n"
            f"• Engine: {self._llm_provider_combo.currentText()}\n"
            f"• Base URL: {url}\n"
            f"• Model: {model}\n\n"
            "Nikki will now use this brain for conversations and reasoning.",
        )

    def _on_toggle_local_brain(self) -> None:
        from nikki.ai import local_brain
        if local_brain.ready():
            local_brain.stop()
            self._local_brain_status_lbl.setText("LiteRT Server: Stopped")
            self._local_brain_status_lbl.setStyleSheet("color: #64748b;")
            self._toggle_local_brain_btn.setText("Start LiteRT Brain")
        else:
            self._local_brain_status_lbl.setText("Starting LiteRT server...")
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

    # --------------------------------------------------------------------------
    # Settings & Profile
    # --------------------------------------------------------------------------
    def _on_save_profile(self) -> None:
        name = self._user_name_input.text().strip()
        city = self._city_input.text().strip()
        if name:
            os.environ["NIKKI_OWNER_NAME"] = name
        if city:
            os.environ["NIKKI_HOME_LOCATION"] = city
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
        self._refresh_camera_devices()

    def _on_quit_app(self) -> None:
        """Trigger complete exit of Nikki."""
        if hasattr(self, "_companion") and self._companion:
            self._companion.request_quit()
        else:
            QApplication.quit()

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt override)
        if self._cam_preview_running:
            self._stop_camera_preview()
        if self._tray_close_chk.isChecked():
            event.ignore()
            self.hide()
        else:
            event.accept()
            self._on_quit_app()
