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
from PySide6.QtGui import QColor, QFontMetrics, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from nikki.ai import ollama_client, threads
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
                from nikki.ai import local_brain

                url = os.getenv("NIKKI_LLM_BASE_URL", "").strip()
                cur_key = keystore.get_secret("NIKKI_LLM_API_KEY") or os.getenv("NIKKI_LLM_API_KEY", "")
                if local_brain.ready():
                    results["brain"] = (True, "Working (built-in brain)")
                elif local_brain.enabled():
                    results["brain"] = (False, "The built-in brain is still loading")
                elif ollama_client.is_ollama_url(url):
                    up = ollama_client.is_running(url)
                    results["brain"] = (up, "Working (Ollama)" if up else "Ollama isn't running: open the Ollama app")
                elif cur_key and cur_key not in ("ollama", "lm-studio"):
                    results["brain"] = (True, "Working (cloud AI)")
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
        self._status_summary.setText("Fixing… (preparing voice and speech)")

        def _do_fix():
            fixed_actions = []
            try:
                stt.preload()
                fixed_actions.append("Speech Recognition Loaded")
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("ui.ui_app_window:295", _nikki_exc)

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
    model_statuses_probed = Signal(dict)
    cameras_found = Signal(list)
    companion_status_changed = Signal()
    mute_state_changed = Signal(bool)
    silent_mode_state_changed = Signal(bool)
    thread_state_changed = Signal(object)
    voice_interrupted = Signal(str)
    screen_visibility_changed = Signal(object)
    sensitive_window_changed = Signal(object)
    cli_providers_scanned = Signal(dict)
    cli_auth_scanned = Signal(dict)
    updates_checked = Signal(object, str)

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
        self._model_probe_busy = False
        self._model_probe_last_ts = 0.0
        self._cli_scan_busy = False
        self.model_statuses_probed.connect(self._apply_model_statuses)
        self.cameras_found.connect(self._fill_camera_devices)

        self._setup_ui()
        self._connect_signals()
        self._camera_scan_pending = True
        self._sync_states_from_companion()
        action = getattr(self._bubble, "_conversation_action", None) if self._bubble is not None else None
        if action is not None:
            action.triggered.connect(lambda _on=False: self._sync_switches())

    def _setup_ui(self) -> None:
        from nikki.ui.ui_material import M

        pal = theme.current()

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

        self._header_brain_pill = QPushButton("Checking…")
        self._header_brain_pill.setMaximumWidth(170)
        self._header_brain_pill.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self._header_brain_pill.setProperty("pill", True)
        self._style_brain_pill(
            f"QPushButton {{ background: {M['high']}; color: {M['onv']}; font-size: 11px; font-weight: 600; "
            f"padding: 2px 10px; border-radius: 12px; border: 1px solid {M['ov']}; }}"
            f"QPushButton:hover {{ border-color: {M['primary']}; color: {M['on']}; }}"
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
        self._screen_notice = QLabel("Screen sharing off · Idle · Private")
        self._screen_notice.setObjectName("screenVisibilityNotice")
        self._screen_notice.setTextFormat(Qt.PlainText)
        self._screen_notice.setWordWrap(True)
        self._refresh_screen_notice()
        self._live_bar_btn = QPushButton("Live bar")
        self._live_bar_btn.setObjectName("openLiveBarBtn")
        self._live_bar_btn.setAccessibleName("Show live control bar")
        self._live_bar_btn.setToolTip("Open or reopen the floating Screen Live Bar without restarting tasks")
        self._live_bar_btn.clicked.connect(self._reopen_live_bar)
        screen_bar = QFrame()
        screen_bar.setObjectName("screenBar")
        screen_bar_layout = QHBoxLayout(screen_bar)
        screen_bar_layout.setContentsMargins(0, 0, 0, 0)
        screen_bar_layout.setSpacing(8)
        screen_bar_layout.addWidget(self._screen_notice, 1)
        screen_bar_layout.addWidget(self._live_bar_btn, 0)
        tabs_parent = self.tabs.parentWidget()
        tabs_layout = tabs_parent.layout() if tabs_parent is not None else None
        if tabs_layout is not None:
            idx = tabs_layout.indexOf(self.tabs)
            tabs_layout.insertWidget(max(idx, 0), screen_bar)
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
        self._check_all_model_statuses(force=True)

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

        layout.addSpacing(12)
        layout.addWidget(section("AI providers & accounts"))
        self._settings_providers_row = LinkRow(
            "brain",
            "purple",
            "Connected AI providers & login status",
            "Manage API keys, local brains, and CLI agent accounts",
        )
        self._settings_providers_row.clicked.connect(self._open_providers_settings)
        layout.addLayout(group([self._settings_providers_row]))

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
        def closed() -> None:
            self._refresh_permissions()
            self._refresh_device_lists()
            self._check_all_model_statuses(force=True)

        ui_onboarding.open_wizard(self._bubble, parent=self, on_closed=closed)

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
        self.companion_status_changed.connect(self._refresh_companion_status)
        self.mute_state_changed.connect(self._on_external_mute_changed)
        self.silent_mode_state_changed.connect(self._on_external_mute_changed)
        self.thread_state_changed.connect(self._on_thread_state_changed)
        self.voice_interrupted.connect(self._on_voice_interrupted_ui)
        self.screen_visibility_changed.connect(self._on_screen_visibility_changed)
        self.sensitive_window_changed.connect(self._on_sensitive_window_changed)
        self.cli_providers_scanned.connect(self._on_cli_providers_scanned)
        self.cli_auth_scanned.connect(self._on_cli_auth_scanned)
        self.updates_checked.connect(self._on_updates_checked)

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
                except Exception as _nikki_exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("ui.ui_app_window:1054", _nikki_exc)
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
        from nikki.ui import ui_buadive_providers as bp
        from nikki.ui import ui_hub_brain

        current_url = os.getenv("NIKKI_LLM_BASE_URL", "").strip()
        current_model = os.getenv("NIKKI_LLM_MODEL", "").strip()
        current_key = keystore.get_secret("NIKKI_LLM_API_KEY") or os.getenv("NIKKI_LLM_API_KEY", "")
        current_backend = os.getenv("NIKKI_LLM_BACKEND", "cloud").strip().lower()
        saved_slug = os.getenv("NIKKI_LLM_PROVIDER", "").strip().lower()

        self._leave_cli_provider()
        prov_idx = bp.infer_combo_index(
            current_url,
            backend=current_backend,
            has_key=bool(current_key and current_key not in ("ollama", "lm-studio", "local")),
            saved_slug=saved_slug,
        )
        spec = bp.spec_for_combo_index(prov_idx)
        self._active_pill_slug = spec.slug

        provider_combo.blockSignals(True)
        provider_combo.setCurrentIndex(prov_idx)
        provider_combo.blockSignals(False)

        url_input = getattr(self, "_llm_url_input", None)
        model_input = getattr(self, "_llm_model_input", None)
        resolved_url = current_url or spec.base_url
        resolved_model = current_model or spec.default_model
        if url_input is not None:
            url_input.setText(resolved_url)
        if model_input is not None:
            model_input.blockSignals(True)
            model_input.setText(resolved_model)
            model_input.blockSignals(False)

        api_key_input = getattr(self, "_api_key_input", None)
        if api_key_input is not None:
            api_key_input.blockSignals(True)
            api_key_input.setText(current_key if (spec.kind == "api" or current_key not in ("ollama", "lm-studio", "local")) else current_key)
            api_key_input.setPlaceholderText(spec.key_placeholder or "API key")
            api_key_input.blockSignals(False)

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

        self._selected_reasoning_effort = bp.normalize_effort(os.getenv("NIKKI_REASONING_EFFORT", ""))
        self._sync_effort_buttons()
        self._sync_provider_pills(spec.slug)
        ui_hub_brain.populate_quick_models(self, spec.slug, resolved_model)

        ollama_card = getattr(self, "_ollama_card", None)
        if ollama_card is not None:
            ollama_card.setVisible(prov_idx == 0)
        cli_banner = getattr(self, "_cli_banner_holder", None)
        if cli_banner is not None:
            cli_banner.setVisible(False)
        auth_row = getattr(self, "_provider_auth_row", None)
        if auth_row is not None:
            auth_row.setVisible(True)
        get_key_btn = getattr(self, "_get_key_btn", None)
        if get_key_btn is not None:
            get_key_btn.setVisible(bool(spec.key_url))
        self._refresh_key_status_ui()
        self._refresh_provider_status_chips(spec.slug)
        if hasattr(self, "_cli_provider_rows"):
            self._refresh_cli_providers_status()
        self._refresh_settings_providers_summary()

        if hasattr(self, "_advanced_chk") and hasattr(self, "_advanced_widgets") and hasattr(self, "_builtin_brain_widgets"):
            self._apply_advanced()

        from nikki.ai import cli_brain

        signed_in = cli_brain.selected()
        if signed_in is not None:
            self._show_cli_provider(signed_in.slug)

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
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("ui.ui_app_window:1202", _nikki_exc)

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
        from nikki.ui.ui_material import M

        info = getattr(self, "_sensitive_window_info", None)
        if info and info.get("sensitive"):
            app = str(info.get("app") or "window").strip()
            reason = str(info.get("reason") or info.get("category") or "sensitive context").strip()
            blocked = bool(info.get("blocked", False))
            prefix = "Blocked sensitive window" if blocked else "Sensitive window detected"
            lbl.setText(f"{prefix} ({app}): {reason}")
            bg, fg, border = (M["red_c"], M["red"], M["red"]) if blocked else (M["amber_c"], M["amber"], M["amber"])
            lbl.setStyleSheet(
                f"#screenVisibilityNotice {{ background: {bg}; color: {fg}; border: 1px solid {border}; border-radius: 10px; padding: 6px 12px; font-size: 12px; font-weight: 600; }}"
            )
            return
        if getattr(self, "_screen_live", False):
            src = getattr(self, "_screen_source", "") or "screen"
            detail = getattr(self, "_screen_detail", "")
            text = f"Screen Live · {src}" + (f" — {detail}" if detail else "")
            lbl.setText(text)
            lbl.setStyleSheet(
                f"#screenVisibilityNotice {{ background: {M['green_c']}; color: {M['green']}; border: 1px solid {M['green']}; border-radius: 10px; padding: 6px 12px; font-size: 12px; font-weight: 600; }}"
            )
            return
        lbl.setText("Screen sharing off · Idle · Private")
        lbl.setStyleSheet(
            f"#screenVisibilityNotice {{ background: {M['high']}; color: {M['onv']}; border: 1px solid {M['ov']}; border-radius: 10px; padding: 6px 12px; font-size: 12px; font-weight: 600; }}"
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

    def _reopen_live_bar(self) -> None:
        self._publish_bus("hud_show_requested")
        try:
            from nikki.ui import ui_task_chip

            ui_task_chip.show_live_bar()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ui.ui_app_window:1381", _nikki_exc)

    def _on_hud_pinned_toggled(self, checked: bool) -> None:
        pinned = bool(checked)
        settings.save("NIKKI_HUD_PINNED", pinned)
        self._publish_bus("hud_pin_changed", pinned=pinned)
        try:
            from nikki.ui import ui_task_chip

            ui_task_chip.sync_pinned_hud(pinned)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ui.ui_app_window:1392", _nikki_exc)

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
        combo = getattr(self, "_cam_backend_combo", None)
        backend = (combo.currentData() if combo is not None else None) or text.split()[0].lower()
        settings.save("NIKKI_CAMERA_BACKEND", str(backend))
        camera.use(backend=str(backend))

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
        backend = str(self._cam_backend_combo.currentData() or b_text.split()[0].lower())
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
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("ui.ui_app_window:1961", _nikki_exc)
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
            running = ollama_client.is_running()
            models = [m["name"] for m in ollama_client.list_models_detailed()] if running else []
            noun = "model" if len(models) == 1 else "models"
            msg = f"Ollama is running · {len(models)} {noun}" if running else "Ollama isn't running"
            self.ollama_status_checked.emit(running, msg, models)

        threading.Thread(target=_check, daemon=True).start()

    def _on_ollama_status_updated(self, running: bool, msg: str, models: list) -> None:
        if hasattr(self, "_ollama_status_lbl"):
            self._ollama_status_lbl.setText(msg)
            self._ollama_status_lbl.setStyleSheet("color: #10b981;" if running else "color: #f59e0b;")

    _MODEL_PROBE_TTL_S = 15.0

    def _check_all_model_statuses(self, force: bool = False) -> None:
        if os.environ.get("PYTEST_CURRENT_TEST"):
            self._apply_model_statuses(self._probe_model_statuses())
            return
        if getattr(self, "_model_probe_busy", False):
            return
        now = time.monotonic()
        last_ts = getattr(self, "_model_probe_last_ts", 0.0)
        if not force and last_ts and (now - last_ts) < self._MODEL_PROBE_TTL_S:
            return
        self._model_probe_busy = True

        def run() -> None:
            try:
                result = self._probe_model_statuses()
                self._model_probe_last_ts = time.monotonic()
                self.model_statuses_probed.emit(result)
            except Exception:
                logging.getLogger(__name__).exception("model status probe failed")
            finally:
                self._model_probe_busy = False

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
        found["ollama"] = ollama_client.is_running()
        found["llm"] = llm.available()
        return found

    def _apply_model_statuses(self, found: dict) -> None:
        from nikki.ui.ui_material import M

        self._last_model_statuses = dict(found)
        voice = found.get("voice")
        label_map = {"kokoro": "natural voice", "omnivoice": "studio voice", "light": "basic Windows voice"}
        tts_lbl = getattr(self, "_tts_status_lbl", None)
        if tts_lbl is not None:
            if voice is None:
                tts_lbl.setText("Not downloaded / Offline fallback")
            elif voice[0] and voice[1] in label_map:
                tts_lbl.setText(f"✓ Voice ready ({label_map[voice[1]]})")
                tts_lbl.setStyleSheet(f"color: {M['green']}; font-weight: 600;")
            else:
                tts_lbl.setText("Voice weights not downloaded (Windows fallback active)")
                tts_lbl.setStyleSheet(f"color: {M['amber']}; font-weight: 600;")

        embed = found.get("embed")
        embed_lbl = getattr(self, "_embed_status_lbl", None)
        embed_btn = getattr(self, "_embed_download_btn", None)
        if embed_lbl is not None:
            if embed is None:
                embed_lbl.setText("Offline hashed recall active")
            elif embed:
                embed_lbl.setText("✓ Memory ready")
                embed_lbl.setStyleSheet(f"color: {M['green']}; font-weight: 600;")
                if embed_btn is not None:
                    embed_btn.setText("✓ Installed")
            else:
                embed_lbl.setText("Not downloaded yet (optional, ~87 MB)")
                embed_lbl.setStyleSheet(f"color: {M['amber']}; font-weight: 600;")
                if embed_btn is not None:
                    embed_btn.setText("📥 Download memory model (~87 MB)")

        stt_ready = found.get("stt")
        stt_lbl = getattr(self, "_stt_status_lbl", None)
        if stt_lbl is not None:
            if stt_ready is None:
                stt_lbl.setText("Offline")
            elif stt_ready:
                stt_lbl.setText("✓ Speech recognition ready")
                stt_lbl.setStyleSheet(f"color: {M['green']}; font-weight: 600;")
            else:
                stt_lbl.setText("Model downloading or uninitialized")
                stt_lbl.setStyleSheet(f"color: {M['amber']}; font-weight: 600;")

        local_lbl = getattr(self, "_local_brain_status_lbl", None)
        local_btn = getattr(self, "_toggle_local_brain_btn", None)
        if local_lbl is not None:
            if found.get("local_brain"):
                local_lbl.setText("✓ Built-in brain is running")
                local_lbl.setStyleSheet(f"color: {M['green']}; font-weight: 600;")
                if local_btn is not None:
                    local_btn.setText("Stop built-in brain")
            else:
                local_lbl.setText("Built-in brain: off")
                local_lbl.setStyleSheet(f"color: {M['onv']};")
                if local_btn is not None:
                    local_btn.setText("Start built-in brain")

        cur_url = os.getenv("NIKKI_LLM_BASE_URL", "")
        cur_model = os.getenv("NIKKI_LLM_MODEL", "")
        brain_lbl = getattr(self, "_brain_status_lbl", None)
        overview_lbl = getattr(self, "_hub_overview_lbl", None)
        header_pill = getattr(self, "_header_brain_pill", None)

        from nikki.ai import cli_brain

        signed_in = cli_brain.selected()
        if signed_in is not None:
            model = cli_brain.selected_model(signed_in)
            problem = cli_brain.last_error(signed_in.slug)
            fg = M["amber"] if problem else M["blue"]
            bg = M["amber_c"] if problem else M["blue_c"]
            if brain_lbl is not None:
                brain_lbl.setText(f"AI brain: {signed_in.label} sign-in ({model})")
                brain_lbl.setStyleSheet(f"color: {fg};")
            if overview_lbl is not None:
                overview_lbl.setText(
                    problem or f"Talking through your {signed_in.label} sign-in ({model}). "
                    f"What you say goes to {signed_in.label}; computer control stays on your other brain."
                )
                overview_lbl.setStyleSheet(f"color: {fg};")
            if header_pill is not None:
                self._set_brain_pill_text(signed_in.label, f"{signed_in.label} sign-in, model: {model}")
                self._style_brain_pill(
                    f"QPushButton {{ background: {bg}; color: {fg}; font-size: 11px; font-weight: 700; "
                    f"padding: 2px 10px; border-radius: 12px; border: 1px solid {fg}; }}"
                )
        elif found.get("ollama") and ("11434" in cur_url or not cur_url):
            if brain_lbl is not None:
                brain_lbl.setText(f"AI brain: Local Ollama ({cur_model or 'Connected'})")
                brain_lbl.setStyleSheet(f"color: {M['green']};")
            if overview_lbl is not None:
                overview_lbl.setText(f"Connected to Ollama on this PC ({cur_model or 'llama3.2'}). Fully private.")
                overview_lbl.setStyleSheet(f"color: {M['green']};")
            if header_pill is not None:
                pill_text = f"Local: {cur_model or 'llama3.2'}"
                self._set_brain_pill_text(pill_text, pill_text)
                self._style_brain_pill(
                    f"QPushButton {{ background: {M['green_c']}; color: {M['green']}; font-size: 11px; font-weight: 700; "
                    f"padding: 2px 10px; border-radius: 12px; border: 1px solid {M['green']}; }}"
                )
        elif found.get("local_brain"):
            if brain_lbl is not None:
                brain_lbl.setText("AI brain: built-in brain")
                brain_lbl.setStyleSheet(f"color: {M['green']};")
            if overview_lbl is not None:
                overview_lbl.setText("Using the built-in brain on this PC. Fully private.")
                overview_lbl.setStyleSheet(f"color: {M['green']};")
            if header_pill is not None:
                self._set_brain_pill_text("Built-in brain", "Using the built-in brain on this PC")
                self._style_brain_pill(
                    f"QPushButton {{ background: {M['green_c']}; color: {M['green']}; font-size: 11px; font-weight: 700; "
                    f"padding: 2px 10px; border-radius: 12px; border: 1px solid {M['green']}; }}"
                )
        elif found.get("llm"):
            from nikki.ai import provider_auth

            spec = provider_auth.active_provider_spec()
            model_short = cur_model.split(",")[0].strip() if cur_model else spec.default_model
            label = f"{spec.label}: {model_short}" if model_short else f"{spec.label} API"
            if brain_lbl is not None:
                brain_lbl.setText(f"AI brain: {label}")
                brain_lbl.setStyleSheet(f"color: {M['blue']};")
            if overview_lbl is not None:
                overview_lbl.setText(f"Using {label}.")
                overview_lbl.setStyleSheet(f"color: {M['blue']};")
            if header_pill is not None:
                self._set_brain_pill_text(label, label)
                self._style_brain_pill(
                    f"QPushButton {{ background: {M['blue_c']}; color: {M['blue']}; font-size: 11px; font-weight: 700; "
                    f"padding: 2px 10px; border-radius: 12px; border: 1px solid {M['blue']}; }}"
                )
        else:
            if brain_lbl is not None:
                brain_lbl.setText("AI brain: off. Set one up on the AI Brain page.")
                brain_lbl.setStyleSheet(f"color: {M['amber']};")
            if overview_lbl is not None:
                overview_lbl.setText("No AI brain connected: basic mode. Commands work, free chat doesn't. Open the Ollama app or add an API key below.")
                overview_lbl.setStyleSheet(f"color: {M['amber']};")
            if header_pill is not None:
                self._set_brain_pill_text("Basic mode", "No AI brain connected — click to open AI setup")
                self._style_brain_pill(
                    f"QPushButton {{ background: {M['amber_c']}; color: {M['amber']}; font-size: 11px; font-weight: 700; "
                    f"padding: 2px 10px; border-radius: 12px; border: 1px solid {M['amber']}; }}"
                )
        if getattr(self, "_provider_status_chips", None):
            active_slug = getattr(self, "_active_pill_slug", "")
            if signed_in is not None:
                active_slug = signed_in.slug
            self._refresh_provider_status_chips(active_slug)

    def _set_brain_pill_text(self, text: str, tooltip: str = "") -> None:
        pill = getattr(self, "_header_brain_pill", None)
        if pill is None:
            return
        pill.setMaximumWidth(170)
        font = pill.font()
        font.setPixelSize(11)
        font.setWeight(font.Weight.Bold)
        fm = QFontMetrics(font)
        avail = max(pill.maximumWidth() - 22, 60)
        pill.setText(fm.elidedText(text, Qt.ElideRight, avail))
        pill.setToolTip(tooltip or text)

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
        self._check_all_model_statuses(force=True)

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
        self._check_all_model_statuses(force=True)

    def _sync_provider_pills(self, slug: str) -> None:
        pills = getattr(self, "_provider_pill_buttons", None) or {}
        for key, btn in pills.items():
            btn.blockSignals(True)
            btn.setChecked(key == slug)
            btn.blockSignals(False)

    def _sync_effort_buttons(self) -> None:
        current = getattr(self, "_selected_reasoning_effort", "")
        buttons = getattr(self, "_effort_buttons", None) or {}
        for key, btn in buttons.items():
            btn.blockSignals(True)
            btn.setChecked(key == current)
            btn.blockSignals(False)

    def _open_providers_settings(self) -> None:
        self.tabs.setCurrentIndex(2)
        if hasattr(self, "_brain_stack"):
            self._brain_stack.setCurrentIndex(3)

    def _cached_ollama_running(self) -> bool:
        return bool((getattr(self, "_last_model_statuses", None) or {}).get("ollama", False))

    def _cached_local_brain_ready(self) -> bool:
        return bool((getattr(self, "_last_model_statuses", None) or {}).get("local_brain", False))

    def _refresh_settings_providers_summary(self) -> None:
        row = getattr(self, "_settings_providers_row", None)
        if row is None:
            return
        from nikki.ai import provider_auth

        in_pytest = bool(os.environ.get("PYTEST_CURRENT_TEST"))
        last_cli = getattr(self, "_last_cli_providers", None)
        if last_cli is not None:
            which_fn = lambda name: next(
                (last_cli.get(s.slug) for s in provider_auth.PROVIDER_SPECS if s.cli_binary == name),
                None,
            )
        elif in_pytest:
            which_fn = None
        else:
            which_fn = lambda _name: None

        kwargs: dict = {
            "probe_cli": False,
            "ollama_running_fn": self._cached_ollama_running,
            "local_ready_fn": self._cached_local_brain_ready,
        }
        if which_fn is not None:
            kwargs["which_fn"] = which_fn
        statuses = provider_auth.scan_all_providers(**kwargs)
        auth_map = getattr(self, "_last_cli_auth", None) or {}
        for slug, cli_st in auth_map.items():
            if slug in statuses:
                old = statuses[slug]
                statuses[slug] = provider_auth.ProviderAuthStatus(
                    slug=old.slug,
                    label=old.label,
                    kind=old.kind,
                    state=cli_st.state,
                    account=cli_st.account,
                    source=old.source,
                    detail=cli_st.detail,
                    binary_path=cli_st.binary_path,
                )
        row.sub.setText(provider_auth.summary_counts(statuses))

    def _refresh_provider_status_chips(self, active_slug: str) -> None:
        from nikki.ai import provider_auth
        from nikki.ui import ui_hub_brain

        api_statuses = {
            spec.slug: provider_auth.probe_api_provider_auth(
                spec,
                ollama_running_fn=self._cached_ollama_running,
                local_ready_fn=self._cached_local_brain_ready,
            )
            for spec in provider_auth.PROVIDER_SPECS
            if spec.kind != "cli"
        }
        ui_hub_brain.refresh_api_provider_rows(self, active_slug, api_statuses)
        self._refresh_settings_providers_summary()

    def _refresh_key_status_ui(self) -> None:
        key_input = getattr(self, "_api_key_input", None)
        status_lbl = getattr(self, "_key_status_lbl", None)
        clear_btn = getattr(self, "_clear_key_btn", None)
        if key_input is None or status_lbl is None:
            return
        from nikki.ui import ui_buadive_providers as bp

        combo = getattr(self, "_llm_provider_combo", None)
        spec = bp.spec_for_combo_index(combo.currentIndex() if combo is not None else 0)
        val = key_input.text().strip()
        is_placeholder_local = val in ("", "ollama", "lm-studio", "local")
        if spec.kind == "local":
            status_lbl.setText("Local · no key needed")
            if clear_btn is not None:
                clear_btn.setVisible(False)
        elif not is_placeholder_local:
            status_lbl.setText("Key entered (saved encrypted on Save)")
            if clear_btn is not None:
                clear_btn.setVisible(True)
                clear_btn.setEnabled(True)
        else:
            from nikki.ai import provider_auth

            env_key, src = provider_auth.resolve_api_key_with_source(
                spec.base_url,
                slug=spec.slug,
                get_secret_fn=lambda _k: "",
            )
            if env_key and src:
                status_lbl.setText(f"Using {src} from environment")
            else:
                status_lbl.setText("No API key set")
            if clear_btn is not None:
                clear_btn.setVisible(True)
                clear_btn.setEnabled(False)

    def _on_provider_pill_clicked(self, slug: str) -> None:
        from nikki.ui import ui_buadive_providers as bp

        spec = bp.SPECS_BY_SLUG.get(slug)
        if spec is None:
            return
        self._active_pill_slug = slug
        self._sync_provider_pills(slug)

        if spec.kind == "cli":
            self._show_cli_provider(slug)
            return

        if spec.combo_index is not None and hasattr(self, "_llm_provider_combo"):
            if self._llm_provider_combo.currentIndex() == spec.combo_index:
                self._on_llm_provider_changed(spec.combo_index)
            else:
                self._llm_provider_combo.setCurrentIndex(spec.combo_index)

    def _show_cli_provider(self, slug: str) -> None:
        """Show a signed-in app without touching the fields of the other brain,
        which stays configured for computer control and as the fallback."""
        from nikki.ai import cli_brain
        from nikki.ui import ui_buadive_providers as bp
        from nikki.ui import ui_hub_brain

        spec = bp.SPECS_BY_SLUG[slug]
        if getattr(self, "_other_brain_model", None) is None:
            self._other_brain_model = self._llm_model_input.text()
        self._active_pill_slug = slug
        self._sync_provider_pills(slug)
        detected = getattr(self, "_last_cli_providers", None)
        if detected is None:
            if os.environ.get("PYTEST_CURRENT_TEST"):
                detected = bp.scan_cli_providers()
                self._last_cli_providers = detected
            else:
                detected = {}
                self._refresh_cli_providers_status()
        ui_hub_brain.refresh_cli_rows(self, detected, getattr(self, "_last_cli_auth", None) or {})
        for name in ("_provider_auth_row", "_ollama_card"):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.setVisible(False)
        in_use = cli_brain.selected()
        saved = in_use is not None and in_use.slug == slug
        self._selected_cli_model = cli_brain.selected_model(spec) if saved else spec.default_model
        self._render_cli_banner(slug)
        ui_hub_brain.populate_quick_models(self, slug, self._selected_cli_model)
        self._llm_model_input.setText(self._selected_cli_model)
        self._detect_models_btn.setVisible(False)
        self._refresh_provider_status_chips(in_use.slug if in_use is not None else "")
        ui_hub_brain.label_other_brain(self, spec.label)
        if not cli_brain.can_chat(slug):
            text = f"Nikki can't chat through {spec.label} yet. Pick another provider."
        elif saved:
            text = f"In use: {spec.label} ({self._selected_cli_model})."
        else:
            text = f"Pick a model, press Test, then Save to talk through {spec.label}."
        self._llm_feedback_lbl.setText(text)
        self._llm_feedback_lbl.setStyleSheet("color: #3b82f6; font-size: 12px;")

    def _leave_cli_provider(self) -> None:
        from nikki.ui import ui_hub_brain

        model = getattr(self, "_other_brain_model", None)
        if model is None:
            return
        self._other_brain_model = None
        self._active_pill_slug = ""
        self._llm_model_input.setText(model)
        self._detect_models_btn.setVisible(True)
        ui_hub_brain.label_other_brain(self, "")

    def _active_cli_spec(self):
        from nikki.ui import ui_buadive_providers as bp

        spec = bp.SPECS_BY_SLUG.get(getattr(self, "_active_pill_slug", ""))
        return spec if spec is not None and spec.kind == "cli" else None

    def _on_quick_model_selected(self, model_id: str) -> None:
        spec = self._active_cli_spec()
        if spec is not None:
            self._llm_model_input.setText(model_id)
            self._llm_feedback_lbl.setText(f"{spec.label} model: {model_id}. Press Test, then Save to use it.")
            self._llm_feedback_lbl.setStyleSheet("color: #3b82f6; font-size: 12px;")
            return
        self._llm_model_input.setText(model_id)

    def _on_model_id_edited(self, text: str) -> None:
        if self._active_cli_spec() is not None:
            self._selected_cli_model = (text or "").strip()
        buttons = getattr(self, "_quick_model_buttons", None) or {}
        target = (text or "").strip().lower()
        for mid, btn in buttons.items():
            btn.blockSignals(True)
            btn.setChecked(mid.lower() == target)
            btn.blockSignals(False)

    def _on_reasoning_effort_clicked(self, level: str) -> None:
        from nikki.ui import ui_buadive_providers as bp

        norm = bp.normalize_effort(level)
        if getattr(self, "_selected_reasoning_effort", "") == norm:
            self._selected_reasoning_effort = ""
        else:
            self._selected_reasoning_effort = norm
        self._sync_effort_buttons()

    def _on_open_provider_key_url(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        from nikki.ui import ui_buadive_providers as bp

        spec = bp.spec_for_combo_index(self._llm_provider_combo.currentIndex())
        if spec.key_url:
            QDesktopServices.openUrl(QUrl(spec.key_url))

    def _on_clear_api_key(self) -> None:
        self._api_key_input.clear()
        os.environ.pop("NIKKI_LLM_API_KEY", None)
        try:
            keystore.set_secret("NIKKI_LLM_API_KEY", "")
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ui.ui_app_window:2558", _nikki_exc)
        try:
            from nikki.core.env_file import update_env

            update_env(keystore.ENV_PATH, {"NIKKI_LLM_API_KEY": ""})
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ui.ui_app_window:2564", _nikki_exc)
        self._refresh_key_status_ui()
        self._llm_feedback_lbl.setText("API key cleared.")
        self._llm_feedback_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")

    def _render_cli_banner(self, slug: str) -> None:
        from nikki.ui import ui_buadive_providers as bp
        from nikki.ui import ui_hub_brain
        from nikki.ui.ui_rows import repolish

        spec = bp.SPECS_BY_SLUG.get(slug)
        banner_holder = getattr(self, "_cli_banner_holder", None)
        banner_lbl = getattr(self, "_cli_banner_lbl", None)
        if spec is None or banner_holder is None or banner_lbl is None:
            return
        detected = getattr(self, "_last_cli_providers", None) or {}
        auth_map = getattr(self, "_last_cli_auth", None) or {}
        path = detected.get(slug)
        status = auth_map.get(slug)
        chip_text, chip_level, summary = ui_hub_brain.format_cli_auth_chip(status, path)

        chip = getattr(self, "_cli_auth_chip", None)
        if chip is not None:
            chip.setText(chip_text)
            chip.setProperty("chip", chip_level)
            repolish(chip)
        acct = getattr(self, "_cli_auth_account_lbl", None)
        if acct is not None:
            acct.setText(summary)
        check_btn = getattr(self, "_cli_check_login_btn", None)
        if check_btn is not None:
            check_btn.setEnabled(bool(path and spec.auth_status_args))
        sign_in_btn = getattr(self, "_cli_sign_in_btn", None)
        if sign_in_btn is not None:
            sign_in_btn.setVisible(bool(path and spec.login_args and chip_level != "ok"))
            sign_in_btn.setEnabled(bool(path and spec.login_args))
        sign_out_btn = getattr(self, "_cli_sign_out_btn", None)
        if sign_out_btn is not None:
            sign_out_btn.setVisible(bool(path and spec.logout_args and chip_level == "ok"))
            sign_out_btn.setEnabled(bool(path and spec.logout_args))

        banner_frame = getattr(self, "_cli_banner_frame", None)
        from nikki.ai import cli_brain

        if path:
            if cli_brain.can_chat(slug):
                about = (
                    f"Nikki talks through this app with your sign-in, so what you say to her goes to {spec.label} and "
                    "counts toward your plan. Computer control stays on your other brain."
                )
            elif slug in cli_brain.CHAT_PROVIDERS:
                about = f"{spec.label} sign-in isn't offered in the installed app. Use an API key instead."
            else:
                about = "Sign-in status only: Nikki can't chat through it yet."
            banner_lbl.setText(f"{spec.label} ({spec.cli_binary}) detected at {path}. {about}")
            if banner_frame is not None:
                banner_frame.setProperty("buaBanner", "ok" if chip_level == "ok" else "info")
        else:
            banner_lbl.setText(
                f"{spec.label} ({spec.cli_binary}) is not installed on this PC, or not on PATH. "
                "Install it and sign in, then press Refresh models."
            )
            if banner_frame is not None:
                banner_frame.setProperty("buaBanner", "info")
        if banner_frame is not None:
            repolish(banner_frame)
            repolish(banner_lbl)
        banner_holder.setVisible(True)
        banner_holder.layout().invalidate()
        banner_holder.layout().activate()
        banner_holder.updateGeometry()

    def _on_cli_auth_action(self, action: str, *, slug: str = "") -> None:
        from nikki.ai import provider_auth

        target = slug or getattr(self, "_active_pill_slug", "")
        spec = provider_auth.SPECS_BY_SLUG.get(target)
        if spec is None or spec.kind != "cli":
            return
        if action == "logout":
            answer = QMessageBox.question(
                self,
                f"Sign out of {spec.label}?",
                f"This runs `{spec.cli_binary} {' '.join(spec.logout_args)}` and may sign you out "
                f"of {spec.label} in your terminal/IDE too.\n\nContinue?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
        ok, msg = provider_auth.launch_cli_auth_command(spec, action)
        self._llm_feedback_lbl.setText(msg)
        self._llm_feedback_lbl.setStyleSheet(
            "color: #10b981; font-size: 12px;" if ok else "color: #f59e0b; font-size: 12px;"
        )
        if ok and action == "logout":
            QTimer.singleShot(1500, lambda s=target: self._probe_single_cli_auth(s))

    def _probe_single_cli_auth(self, slug: str) -> None:
        from nikki.ai import provider_auth

        spec = provider_auth.SPECS_BY_SLUG.get(slug)
        if spec is None or spec.kind != "cli":
            return

        def _probe() -> None:
            status = provider_auth.probe_cli_auth(spec)
            try:
                self.cli_auth_scanned.emit({slug: status})
            except RuntimeError:
                pass

        threading.Thread(target=_probe, name=f"cli-auth-{slug}", daemon=True).start()

    def _on_check_selected_cli_login(self) -> None:
        from nikki.ai import provider_auth

        slug = getattr(self, "_active_pill_slug", "")
        spec = provider_auth.SPECS_BY_SLUG.get(slug)
        if spec is None or spec.kind != "cli":
            return
        btn = getattr(self, "_cli_check_login_btn", None)
        acct = getattr(self, "_cli_auth_account_lbl", None)
        if btn is not None:
            btn.setEnabled(False)
        if acct is not None:
            acct.setText(f"Checking {spec.label} login status…")
        self._probe_single_cli_auth(slug)

    def _refresh_cli_providers_status(self, *, probe_auth: bool = True) -> None:
        from nikki.ui import ui_buadive_providers as bp

        if getattr(self, "_cli_scan_busy", False):
            return
        self._cli_scan_busy = True

        def _scan() -> None:
            try:
                detected = bp.scan_cli_providers()
                try:
                    self.cli_providers_scanned.emit(detected)
                except RuntimeError:
                    return
                if probe_auth and not os.environ.get("PYTEST_CURRENT_TEST"):
                    statuses = bp.scan_cli_auth_statuses()
                    try:
                        self.cli_auth_scanned.emit(statuses)
                    except RuntimeError:
                        pass
            finally:
                self._cli_scan_busy = False

        threading.Thread(target=_scan, name="scan-cli-providers", daemon=True).start()

    def _on_cli_providers_scanned(self, detected: dict) -> None:
        from nikki.ui import ui_hub_brain

        self._last_cli_providers = dict(detected)
        ui_hub_brain.refresh_cli_rows(self, detected, getattr(self, "_last_cli_auth", None))
        self._refresh_settings_providers_summary()
        active_slug = getattr(self, "_active_pill_slug", "")
        from nikki.ui import ui_buadive_providers as bp

        spec = bp.SPECS_BY_SLUG.get(active_slug)
        if spec is not None and spec.kind == "cli":
            self._render_cli_banner(active_slug)

    def _on_cli_auth_scanned(self, statuses: dict) -> None:
        from nikki.ui import ui_buadive_providers as bp
        from nikki.ui import ui_hub_brain

        merged = dict(getattr(self, "_last_cli_auth", None) or {})
        merged.update(statuses)
        self._last_cli_auth = merged
        ui_hub_brain.refresh_cli_rows(self, getattr(self, "_last_cli_providers", None) or {}, merged)
        self._refresh_settings_providers_summary()
        active_slug = getattr(self, "_active_pill_slug", "")
        spec = bp.SPECS_BY_SLUG.get(active_slug)
        if spec is not None and spec.kind == "cli":
            self._render_cli_banner(active_slug)

    def _on_refresh_models_and_providers(self) -> None:
        self._refresh_cli_providers_status()
        self._check_all_model_statuses(force=True)
        self._on_fetch_local_models()

    def _on_check_updates_clicked(self) -> None:
        btn = getattr(self, "_check_updates_btn", None)
        lbl = getattr(self, "_update_status_lbl", None)
        if btn is not None:
            btn.setEnabled(False)
        if lbl is not None:
            lbl.setText("Checking for updates…")

        def _run() -> None:
            from nikki.core import updater

            feed = os.getenv("NIKKI_UPDATE_URL", "").strip()
            if not feed:
                self.updates_checked.emit(None, "no_feed")
                return
            try:
                info = updater.check_for_update(feed_url=feed)
                self.updates_checked.emit(info, "")
            except Exception as exc:
                self.updates_checked.emit(None, str(exc))

        threading.Thread(target=_run, name="check-updates", daemon=True).start()

    def _on_updates_checked(self, info: object, err: str) -> None:
        from nikki.core import version

        btn = getattr(self, "_check_updates_btn", None)
        lbl = getattr(self, "_update_status_lbl", None)
        if btn is not None:
            btn.setEnabled(True)
        if lbl is None:
            return
        if err == "no_feed":
            lbl.setText(f"Current version {version.APP_VERSION} · No update feed URL configured.")
        elif err:
            lbl.setText(f"Update check failed: {err}")
        elif info is not None and getattr(info, "version", None):
            lbl.setText(f"Update available: v{info.version} (current v{version.APP_VERSION})")
        else:
            lbl.setText(f"Up to date (v{version.APP_VERSION}).")

    def _on_llm_provider_changed(self, index: int) -> None:
        from nikki.ui import ui_buadive_providers as bp
        from nikki.ui import ui_hub_brain

        self._leave_cli_provider()
        spec = bp.spec_for_combo_index(index)
        self._active_pill_slug = spec.slug
        self._sync_provider_pills(spec.slug)

        banner_holder = getattr(self, "_cli_banner_holder", None)
        if banner_holder is not None:
            banner_holder.setVisible(False)
        auth_row = getattr(self, "_provider_auth_row", None)
        if auth_row is not None:
            auth_row.setVisible(True)

        if index == 0:
            self._llm_url_input.setText("http://127.0.0.1:11434/v1")
            cur = self._llm_model_input.text().strip()
            if not cur or any(tok in cur.lower() for tok in ("gemini", "gpt-", "claude-", "o4-")):
                self._llm_model_input.setText("llama3.2:3b")
            self._api_key_input.setText("ollama")
            self._llm_feedback_lbl.setText("Ollama runs on this PC, so nothing leaves it. Open the Ollama app if it is stopped.")
            self._llm_feedback_lbl.setStyleSheet("color: #3b82f6; font-size: 12px;")
            self._ollama_card.setVisible(True)
            self._get_key_btn.setVisible(False)
        elif index == 1:
            self._llm_url_input.setText("http://127.0.0.1:1234/v1")
            cur = self._llm_model_input.text().strip()
            if not cur or any(tok in cur.lower() for tok in ("gemini", "gpt-", "claude-", "o4-")):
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
            self._llm_feedback_lbl.setText("Press \"Get a key\", paste the key, then press Test and Save.")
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
            ui_hub_brain.populate_quick_models(self, spec.slug, self._llm_model_input.text())
            self._refresh_key_status_ui()
            self._refresh_provider_status_chips(spec.slug)
            return
        elif index == 5:
            self._llm_url_input.setText("https://api.openai.com/v1")
            self._llm_model_input.setText("gpt-4o-mini")
            saved_key = keystore.get_secret("NIKKI_LLM_API_KEY") or ""
            self._api_key_input.setText(saved_key if saved_key not in ("ollama", "lm-studio", "local") else "")
            self._llm_feedback_lbl.setText("Paste your OpenAI API key, choose a model and reasoning effort, then press Save.")
            self._llm_feedback_lbl.setStyleSheet("color: #3b82f6; font-size: 12px;")
            self._ollama_card.setVisible(False)
            self._get_key_btn.setVisible(True)
        elif index == 6:
            self._llm_url_input.setText("https://api.anthropic.com/v1")
            self._llm_model_input.setText("claude-sonnet-5-6")
            saved_key = keystore.get_secret("NIKKI_LLM_API_KEY") or ""
            self._api_key_input.setText(saved_key if saved_key not in ("ollama", "lm-studio", "local") else "")
            self._llm_feedback_lbl.setText("Paste your Anthropic API key, choose a model, then press Save.")
            self._llm_feedback_lbl.setStyleSheet("color: #3b82f6; font-size: 12px;")
            self._ollama_card.setVisible(False)
            self._get_key_btn.setVisible(True)

        self._api_key_input.setPlaceholderText(spec.key_placeholder or "API key")
        ui_hub_brain.populate_quick_models(self, spec.slug, self._llm_model_input.text())
        self._refresh_key_status_ui()
        self._refresh_provider_status_chips(spec.slug)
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
                except Exception as _nikki_exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("ui.ui_app_window:2896", _nikki_exc)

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

    def _test_cli_provider(self, spec) -> None:
        from nikki.ai import cli_brain

        model = getattr(self, "_selected_cli_model", "") or spec.default_model
        effort = getattr(self, "_selected_reasoning_effort", "")
        self._llm_feedback_lbl.setText(f"Asking {spec.label} for a short reply...")
        self._llm_feedback_lbl.setStyleSheet("color: #3b82f6; font-size: 12px;")

        def _do_test() -> None:
            ok, msg = cli_brain.test(spec.slug, model, effort)
            try:
                self.llm_test_finished.emit(ok, f"✓ {msg}" if ok else msg, f"{spec.label} sign-in, model: {model}")
            except RuntimeError:
                pass

        threading.Thread(target=_do_test, name=f"cli-test-{spec.slug}", daemon=True).start()

    def _on_test_llm_connection(self) -> None:
        signed_in = self._active_cli_spec()
        if signed_in is not None:
            self._test_cli_provider(signed_in)
            return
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
                except Exception as _nikki_exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("ui.ui_app_window:2976", _nikki_exc)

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
            self._check_all_model_statuses(force=True)
        else:
            self._llm_feedback_lbl.setText(f"❌ {msg}")
            self._llm_feedback_lbl.setStyleSheet("color: #ef4444; font-weight: bold; font-size: 12px;")
            tip = "" if self._active_cli_spec() is not None else "\n\nTip: If using Ollama, ensure it is started and has a model downloaded."
            QMessageBox.warning(self, "Connection Failed", f"Could not connect to AI Brain:\n\n{details}\n{msg}{tip}")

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
        self._check_all_model_statuses(force=True)
        self._embed_download_btn.setEnabled(True)
        if ok:
            self._embed_status_lbl.setText("✓ " + msg)
            self._embed_status_lbl.setStyleSheet("color: #10b981; font-weight: 600;")
            if not self._embed_recall_chk.isChecked():
                self._embed_recall_chk.setChecked(True)
        else:
            self._embed_status_lbl.setText(f"❌ {msg}")
            self._embed_status_lbl.setStyleSheet("color: #ef4444; font-weight: 600;")

    def _save_cli_provider(self, spec) -> None:
        from nikki.ai import cli_brain
        from nikki.ui import ui_buadive_providers as bp
        from nikki.ui import ui_hub_brain

        if not cli_brain.can_chat(spec.slug):
            self._llm_feedback_lbl.setText(f"Not saved: Nikki can't chat through {spec.label} here. Pick another provider.")
            self._llm_feedback_lbl.setStyleSheet("color: #f59e0b; font-size: 12px;")
            return
        model = getattr(self, "_selected_cli_model", "") or spec.default_model
        stored = [
            settings.save(name, value) for name, value in (
                ("NIKKI_LLM_PROVIDER", spec.slug),
                ("NIKKI_CLI_MODEL", model),
                ("NIKKI_REASONING_EFFORT", bp.normalize_effort(getattr(self, "_selected_reasoning_effort", ""))),
                ("NIKKI_RESPONSE_LENGTH", self._response_length_combo.currentData() or "short"),
            )
        ]
        cli_brain.clear_errors()
        cli_brain.prewarm_in_background()
        ui_hub_brain.refresh_cli_rows(self, getattr(self, "_last_cli_providers", None) or {})
        self._refresh_provider_status_chips(spec.slug)
        self._check_all_model_statuses(force=True)
        note = "" if all(stored) else " It couldn't be written to .env, so it lasts until Nikki restarts."
        self._llm_feedback_lbl.setText(f"✓ Nikki now talks through {spec.label} ({model}).{note}")
        self._llm_feedback_lbl.setStyleSheet("color: #10b981; font-weight: bold; font-size: 12px;")
        QMessageBox.information(
            self,
            "Brain saved",
            f"Saved! Nikki will talk through your {spec.label} sign-in from now on.{note}\n\n"
            f"• Model: {model}\n"
            f"• What you say to her goes to {spec.label} and counts toward your plan\n"
            "• Computer control stays on your other brain, which also answers if this one can't",
        )

    def _on_save_llm_config(self) -> None:
        signed_in = self._active_cli_spec()
        if signed_in is not None:
            self._save_cli_provider(signed_in)
            return
        from nikki.ui import ui_buadive_providers as bp

        url = self._llm_url_input.text().strip()
        model = self._llm_model_input.text().strip()
        key = self._api_key_input.text().strip()
        prov_idx = self._llm_provider_combo.currentIndex()
        provider_slug = bp.spec_for_combo_index(prov_idx).slug
        effort = bp.normalize_effort(getattr(self, "_selected_reasoning_effort", ""))
        backend = self._llm_backend_combo.currentData() or ("local" if prov_idx == 4 else "cloud")
        resp_len = self._response_length_combo.currentData() or "short"

        if url:
            os.environ["NIKKI_LLM_BASE_URL"] = url
        if model:
            os.environ["NIKKI_LLM_MODEL"] = model
        os.environ["NIKKI_LLM_PROVIDER"] = provider_slug
        if effort:
            os.environ["NIKKI_REASONING_EFFORT"] = effort
        else:
            os.environ.pop("NIKKI_REASONING_EFFORT", None)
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
                "NIKKI_LLM_PROVIDER": provider_slug,
                "NIKKI_REASONING_EFFORT": effort,
                "NIKKI_LLM_BACKEND": backend,
                "NIKKI_RESPONSE_LENGTH": resp_len,
            }
            if not key_stored:
                updates["NIKKI_LLM_API_KEY"] = key
            update_env(keystore.ENV_PATH, updates)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ui.ui_app_window:3116", _nikki_exc)

        from nikki.ai import cli_brain

        cli_brain.prewarm_in_background()
        self._refresh_key_status_ui()
        self._refresh_provider_status_chips(provider_slug)
        self._llm_feedback_lbl.setText("✓ Configuration saved and applied!")
        self._llm_feedback_lbl.setStyleSheet("color: #10b981; font-weight: bold; font-size: 12px;")
        self._check_all_model_statuses(force=True)
        effort_line = f"\n• Reasoning effort: {effort}" if effort else ""
        QMessageBox.information(
            self,
            "Brain saved",
            f"Saved! Nikki will use this brain from now on.\n\n"
            f"• Brain: {self._llm_provider_combo.currentText()}\n"
            f"• Model: {model}{effort_line}\n"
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
            self._model_probe_last_ts = 0.0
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
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("ui.ui_app_window:3171", _nikki_exc)

    def _on_bootstrapper_done(self, ok: bool, err: str = "") -> None:
        self._deps_progress.setVisible(False)
        if ok:
            self._deps_status_lbl.setText("✓ All AI packages installed successfully!")
            self._deps_status_lbl.setStyleSheet("color: #10b981; font-weight: 600;")
            self._check_all_model_statuses(force=True)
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
                except Exception as _nikki_exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("ui.ui_app_window:3195", _nikki_exc)
        if city:
            settings.save("NIKKI_HOME_LOCATION", city)
            if sem_mem is not None and hasattr(sem_mem, "remember"):
                try:
                    sem_mem.remember("lives_in", city, source="profile", confidence=1.0)
                except Exception as _nikki_exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("ui.ui_app_window:3202", _nikki_exc)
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
