"""GUI Model Downloader dialog — zero-terminal voice & speech setup.

Completely redesigned for Nikki v2:
- Per-model cards with icons, descriptions, progress bars and status badges
- Retry individual models on failure
- Themed with Palette (dark/light aware)
- _run_bootstrap_downloader() for the slim frozen build bootstrapper
"""
from __future__ import annotations

import threading

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    QFrame,
)

from nikki.core.model_downloader import ModelDownloader, ModelSpec
from nikki.ui import theme, ui_logo


def _status_color(status: str, pal: theme.Palette) -> str:
    return {
        "ready": "#22c55e",
        "downloading": pal.accent,
        "error": "#ef4444",
        "pending": pal.text_muted,
    }.get(status, pal.text_muted)


def _status_label(status: str) -> str:
    return {
        "ready": "✓ Ready",
        "downloading": "⏳ Downloading…",
        "error": "✗ Failed",
        "pending": "○ Not downloaded",
    }.get(status, status.title())


class _ModelCard(QFrame):
    """A styled card showing one ModelSpec with progress bar and status."""

    retry_requested = Signal(str)

    def __init__(self, spec: ModelSpec, initial_status: dict, pal: theme.Palette,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._spec = spec
        self._pal = pal
        self._apply_card_style()

        layout = QVBoxLayout(self)
        layout.setSpacing(6)

        header = QHBoxLayout()
        name_lbl = QLabel(f"<b>{spec.name}</b>  <span style='color:{pal.text_muted};font-size:11px;'>~{spec.size_mb} MB</span>")
        name_lbl.setTextFormat(Qt.TextFormat.RichText)
        header.addWidget(name_lbl, stretch=1)

        self._badge = QLabel()
        self._badge.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(self._badge)
        layout.addLayout(header)

        desc = QLabel(spec.description)
        desc.setWordWrap(True)
        desc.setStyleSheet(f"color: {pal.text_muted}; font-size: 12px;")
        layout.addWidget(desc)

        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.setTextVisible(False)
        self._bar.setFixedHeight(6)
        self._bar.setStyleSheet(
            f"QProgressBar {{ border: none; border-radius: 3px; background: {pal.control}; }}"
            f"QProgressBar::chunk {{ border-radius: 3px; background: {pal.accent}; }}"
        )
        layout.addWidget(self._bar)

        bottom = QHBoxLayout()
        self._msg = QLabel()
        self._msg.setStyleSheet(f"font-size: 11px; color: {pal.text_muted};")
        self._msg.setWordWrap(True)
        bottom.addWidget(self._msg, stretch=1)

        self._retry_btn = QPushButton("↺ Retry")
        self._retry_btn.setFixedHeight(26)
        self._retry_btn.setVisible(False)
        self._retry_btn.setStyleSheet(
            f"QPushButton {{ background: {pal.control}; color: {pal.text}; border: 1px solid {pal.border};"
            f"  border-radius: 4px; padding: 2px 10px; font-size: 11px; }}"
            f"QPushButton:hover {{ background: {pal.control_hover}; }}"
        )
        self._retry_btn.clicked.connect(lambda: self.retry_requested.emit(spec.key))
        bottom.addWidget(self._retry_btn)
        layout.addLayout(bottom)

        self._update(initial_status)

    def _apply_card_style(self) -> None:
        pal = self._pal
        self.setStyleSheet(
            f"_ModelCard {{ background: {pal.surface}; border: 1px solid {pal.border};"
            f" border-radius: 8px; padding: 12px; }}"
        )
        self.setFrameShape(QFrame.Shape.StyledPanel)

    def update_status(self, status: str, progress: int, message: str) -> None:
        self._update({"status": status, "progress": progress, "message": message})

    def _update(self, st: dict) -> None:
        status = st.get("status", "pending")
        pct = st.get("progress", 0)
        msg = st.get("message", "")

        color = _status_color(status, self._pal)
        self._badge.setText(
            f"<span style='color:{color}; font-size:11px; font-weight:600;'>{_status_label(status)}</span>"
        )
        self._badge.setTextFormat(Qt.TextFormat.RichText)
        self._bar.setValue(pct)

        if status == "ready":
            chunk_color = "#22c55e"
        elif status == "error":
            chunk_color = "#ef4444"
        else:
            chunk_color = self._pal.accent
        self._bar.setStyleSheet(
            f"QProgressBar {{ border: none; border-radius: 3px; background: {self._pal.control}; }}"
            f"QProgressBar::chunk {{ border-radius: 3px; background: {chunk_color}; }}"
        )

        display_msg = msg if len(msg) <= 120 else "…" + msg[-117:]
        self._msg.setText(display_msg)
        self._retry_btn.setVisible(status == "error")


class ModelDownloaderDialog(QDialog):
    _progress_signal = Signal(str, str, int, str)
    _finished_signal = Signal(bool)

    def __init__(self, downloader: ModelDownloader | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.downloader = downloader or ModelDownloader()
        self._pal = theme.current()
        self._cards: dict[str, _ModelCard] = {}

        self.setWindowTitle("Nikki — Download Voice & Speech Models")
        self.setWindowIcon(ui_logo.app_icon())
        self.resize(520, 420)
        self.setMinimumWidth(420)
        self._apply_theme()
        self._build_ui()

        self._progress_signal.connect(self._on_progress)
        self._finished_signal.connect(self._on_finished)

    def _apply_theme(self) -> None:
        pal = self._pal
        self.setStyleSheet(
            f"QDialog {{ background: {pal.surface_alt}; color: {pal.text}; }}"
            f"QLabel  {{ color: {pal.text}; }}"
            f"QScrollArea, QWidget#scroll_content {{ background: {pal.surface_alt}; border: none; }}"
        )

    def _build_ui(self) -> None:
        pal = self._pal
        root = QVBoxLayout(self)
        root.setSpacing(12)
        root.setContentsMargins(20, 20, 20, 16)

        hdr_icon = QLabel("🎙️")
        hdr_icon.setStyleSheet("font-size: 28px;")
        hdr_title = QLabel("<b>Voice & Speech Models</b>")
        hdr_title.setStyleSheet(f"font-size: 16px; color: {pal.text};")
        hdr_desc = QLabel(
            "Download Nikki's local speech and voice models once so you can "
            "talk offline with no terminal setup."
        )
        hdr_desc.setWordWrap(True)
        hdr_desc.setStyleSheet(f"color: {pal.text_muted}; font-size: 12px;")

        hdr_row = QHBoxLayout()
        hdr_row.addWidget(hdr_icon)
        hdr_row.addSpacing(8)
        hdr_right = QVBoxLayout()
        hdr_right.setSpacing(2)
        hdr_right.addWidget(hdr_title)
        hdr_right.addWidget(hdr_desc)
        hdr_row.addLayout(hdr_right)
        root.addLayout(hdr_row)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {pal.border};")
        root.addWidget(sep)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll_content = QWidget()
        scroll_content.setObjectName("scroll_content")
        cards_layout = QVBoxLayout(scroll_content)
        cards_layout.setSpacing(10)
        cards_layout.setContentsMargins(0, 0, 0, 0)

        for spec in self.downloader.specs:
            st = self.downloader.statuses[spec.key]
            card = _ModelCard(spec, st, pal)
            card.retry_requested.connect(self._retry_one)
            self._cards[spec.key] = card
            cards_layout.addWidget(card)

        cards_layout.addStretch(1)
        scroll.setWidget(scroll_content)
        root.addWidget(scroll, stretch=1)

        self._overall_bar = QProgressBar()
        self._overall_bar.setRange(0, 100)
        self._overall_bar.setTextVisible(False)
        self._overall_bar.setFixedHeight(8)
        self._overall_bar.setValue(self._overall_progress())
        self._overall_bar.setStyleSheet(
            f"QProgressBar {{ border: none; border-radius: 4px; background: {pal.control}; }}"
            f"QProgressBar::chunk {{ border-radius: 4px; background: {pal.accent}; }}"
        )
        root.addWidget(self._overall_bar)

        self._status_lbl = QLabel(self._overall_status_text())
        self._status_lbl.setStyleSheet(f"color: {pal.text_muted}; font-size: 11px;")
        self._status_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self._status_lbl)

        btn_row = QHBoxLayout()
        self._skip_btn = QPushButton("Skip for Now")
        self._skip_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {pal.text_muted}; border: 1px solid {pal.border};"
            f" border-radius: 6px; padding: 8px 20px; font-size: 13px; }}"
            f"QPushButton:hover {{ background: {pal.control}; color: {pal.text}; }}"
        )
        self._skip_btn.clicked.connect(self.reject)

        self._download_btn = QPushButton("⬇  Download All")
        self._download_btn.setStyleSheet(
            f"QPushButton {{ background: {pal.accent}; color: {pal.on_accent}; border: none;"
            f" border-radius: 6px; padding: 8px 24px; font-size: 13px; font-weight: 600; }}"
            f"QPushButton:hover {{ background: {pal.accent_hover}; }}"
            f"QPushButton:pressed {{ background: {pal.accent_pressed}; }}"
            f"QPushButton:disabled {{ background: {pal.control}; color: {pal.text_muted}; }}"
        )
        self._download_btn.clicked.connect(self._start_downloads)

        if self.downloader.all_ready():
            self._download_btn.setText("✓  All Ready")
            self._download_btn.setEnabled(False)
            self._skip_btn.setText("Continue")

        btn_row.addWidget(self._skip_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self._download_btn)
        root.addLayout(btn_row)

    def _start_downloads(self) -> None:
        self._download_btn.setEnabled(False)
        self._skip_btn.setEnabled(False)
        self._status_lbl.setText("Downloading — please wait…")
        threading.Thread(
            target=lambda: self._finished_signal.emit(
                self.downloader.download_all(on_progress=self._progress_signal.emit)
            ),
            daemon=True,
        ).start()

    def _retry_one(self, key: str) -> None:
        self._download_btn.setEnabled(False)
        self._skip_btn.setEnabled(False)
        card = self._cards.get(key)
        if card:
            card.update_status("downloading", 5, "Retrying…")
        threading.Thread(
            target=lambda: self._finished_signal.emit(
                self.downloader.download_one(key, on_progress=self._progress_signal.emit)
            ),
            daemon=True,
        ).start()

    def _on_progress(self, key: str, status: str, pct: int, msg: str) -> None:
        card = self._cards.get(key)
        if card:
            card.update_status(status, pct, msg)
        self._overall_bar.setValue(self._overall_progress())
        self._status_lbl.setText(self._overall_status_text())

    def _on_finished(self, ok: bool) -> None:
        self._overall_bar.setValue(self._overall_progress())
        self._status_lbl.setText(self._overall_status_text())
        self._download_btn.setEnabled(not ok)
        self._skip_btn.setEnabled(True)
        if ok:
            self._download_btn.setText("✓  All Ready")
            self._download_btn.setEnabled(False)
            self._skip_btn.setText("Continue")
        else:
            self._download_btn.setText("↺  Retry Failed")
            self._status_lbl.setText("Some models failed — click Retry on the card or try again.")

    def _overall_progress(self) -> int:
        statuses = self.downloader.statuses
        total = max(len(statuses), 1)
        return int(sum(v["progress"] for v in statuses.values()) / total)

    def _overall_status_text(self) -> str:
        statuses = self.downloader.statuses
        n_ready = sum(1 for v in statuses.values() if v["status"] == "ready")
        n_total = len(statuses)
        if n_ready == n_total:
            return f"✓ All {n_total} models ready"
        n_err = sum(1 for v in statuses.values() if v["status"] == "error")
        if n_err:
            return f"{n_ready}/{n_total} ready · {n_err} failed"
        n_dl = sum(1 for v in statuses.values() if v["status"] == "downloading")
        if n_dl:
            return f"Downloading {n_dl} model(s)…"
        return f"{n_ready}/{n_total} ready"


def _friendly_step(message: str) -> str:
    text = " ".join(message.split())
    return text[:110] + "…" if len(text) > 110 else text or "Working…"


class _BootstrapDialog(QDialog):
    """Shown on first launch of a slim frozen build to download pip packages."""

    _log_signal = Signal(str)
    _progress_signal = Signal(int)
    _finished_signal = Signal(bool, str)
    _status_signal = Signal(str)

    def __init__(self, bootstrap_module, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._module = bootstrap_module
        self._pal = theme.current()
        try:
            self._voice_only = bool(bootstrap_module.light_install())
        except Exception:
            self._voice_only = False

        self.setWindowTitle("Nikki — Getting ready")
        self.setWindowIcon(ui_logo.app_icon())
        self.resize(540, 300)
        self.setMinimumWidth(440)
        self._build_ui()

        self._log_signal.connect(self._append_log)
        self._progress_signal.connect(self._bar.setValue)
        self._status_signal.connect(self._status_lbl.setText)
        self._finished_signal.connect(self._on_finished)

    def _build_ui(self) -> None:
        pal = self._pal
        self.setStyleSheet(
            f"QDialog {{ background: {pal.surface_alt}; color: {pal.text}; }}"
            f"QLabel {{ color: {pal.text}; }}"
            f"QTextEdit {{ background: {pal.surface}; color: {pal.text}; border: 1px solid {pal.border};"
            f"  border-radius: 6px; font-family: Consolas, monospace; font-size: 11px; }}"
        )
        root = QVBoxLayout(self)
        root.setSpacing(14)
        root.setContentsMargins(24, 22, 24, 18)

        title = QLabel("Downloading Nikki's voice" if self._voice_only else "Getting Nikki ready")
        title.setStyleSheet(f"font-size: 19px; font-weight: 700; color: {pal.text};")
        desc = QLabel(
            "One small download (about 10 MB) so Nikki can talk. It only happens once and takes a few seconds."
            if self._voice_only
            else "Nikki needs to download her speech and voice tools once (about 2 GB). "
            "Keep this window open. It can take a few minutes."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet(f"color: {pal.text_muted}; font-size: 13px;")
        root.addWidget(title)
        root.addWidget(desc)

        self._status_lbl = QLabel("Ready when you are.")
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setStyleSheet(f"color: {pal.text}; font-size: 14px; font-weight: 600;")
        root.addSpacing(6)
        root.addWidget(self._status_lbl)

        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.setTextVisible(True)
        self._bar.setFixedHeight(18)
        self._bar.setStyleSheet(
            f"QProgressBar {{ border: none; border-radius: 9px; background: {pal.control}; color: {pal.text};"
            f" text-align: center; font-size: 11px; font-weight: 600; }}"
            f"QProgressBar::chunk {{ border-radius: 9px; background: {pal.accent}; }}"
        )
        root.addWidget(self._bar)

        self._details_btn = QPushButton("Show details")
        self._details_btn.setFlat(True)
        self._details_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._details_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {pal.accent}; border: none; padding: 2px 0;"
            f" text-align: left; font-size: 12px; }}"
            f"QPushButton:hover {{ text-decoration: underline; }}"
        )
        self._details_btn.clicked.connect(self._toggle_details)
        root.addWidget(self._details_btn, alignment=Qt.AlignmentFlag.AlignLeft)

        self._log = QTextEdit()
        self._log.setReadOnly(True)
        self._log.setMinimumHeight(150)
        self._log.hide()
        root.addWidget(self._log, stretch=1)
        root.addStretch(1)

        btn_row = QHBoxLayout()
        self._skip_btn = QPushButton("Skip (No Voice)" if self._voice_only else "Skip for now")
        self._skip_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {pal.text_muted}; border: 1px solid {pal.border};"
            f" border-radius: 8px; padding: 9px 18px; font-size: 13px; }}"
            f"QPushButton:hover {{ background: {pal.control}; color: {pal.text}; }}"
        )
        self._skip_btn.clicked.connect(self._on_skip)

        self._dl_btn = QPushButton("Download (about 10 MB)" if self._voice_only else "Download (about 2 GB)")
        self._dl_btn.setStyleSheet(
            f"QPushButton {{ background: {pal.accent}; color: {pal.on_accent}; border: none;"
            f" border-radius: 8px; padding: 9px 22px; font-size: 14px; font-weight: 600; }}"
            f"QPushButton:hover {{ background: {pal.accent_hover}; }}"
            f"QPushButton:disabled {{ background: {pal.control}; color: {pal.text_muted}; }}"
        )
        self._dl_btn.clicked.connect(self._start)

        btn_row.addWidget(self._skip_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self._dl_btn)
        root.addLayout(btn_row)

    def _toggle_details(self) -> None:
        show = not self._log.isVisible()
        self._log.setVisible(show)
        self._details_btn.setText("Hide details" if show else "Show details")
        self.resize(self.width(), 470 if show else 300)

    def _start(self) -> None:
        self._dl_btn.setEnabled(False)
        self._skip_btn.setEnabled(False)
        self._status_lbl.setText("Starting the download…")
        self._bar.setValue(0)

        def _run() -> None:
            try:
                def _handle_progress(*args):
                    if len(args) >= 2:
                        pct, msg = args[0], args[1]
                    elif len(args) == 1:
                        pct, msg = 50, args[0]
                    else:
                        return
                    if isinstance(pct, int):
                        self._progress_signal.emit(pct)
                    self._log_signal.emit(str(msg))
                    self._status_signal.emit(_friendly_step(str(msg)))

                ok = self._module.bootstrap(progress_cb=_handle_progress)
                self._finished_signal.emit(ok, "Done!" if ok else "Some packages failed.")
            except Exception as exc:
                self._finished_signal.emit(False, f"Error: {exc}")

        threading.Thread(target=_run, daemon=True).start()

    def _on_skip(self) -> None:
        try:
            if hasattr(self._module, "mark_skipped"):
                self._module.mark_skipped()
        except Exception:
            pass
        self.reject()

    def _append_log(self, text: str) -> None:
        self._log.append(text.rstrip())
        self._log.ensureCursorVisible()

    def _on_finished(self, ok: bool, msg: str) -> None:
        self._bar.setValue(100 if ok else self._bar.value())
        self._skip_btn.setEnabled(True)
        if ok:
            self._status_lbl.setText("All set. Nikki is ready.")
            self._dl_btn.setText("Continue")
            self._dl_btn.setEnabled(True)
            self._dl_btn.clicked.disconnect()
            self._dl_btn.clicked.connect(self.accept)
            if self._voice_only:
                QTimer.singleShot(800, self.accept)
        else:
            self._status_lbl.setText("That didn't finish. Check your internet connection, then press Try again.")
            if not self._log.isVisible():
                self._toggle_details()
            self._append_log(msg)
            self._dl_btn.setText("Try again")
            self._dl_btn.setEnabled(True)
            self._dl_btn.clicked.disconnect()
            self._dl_btn.clicked.connect(self._start)


def _run_bootstrap_downloader(bootstrap_module) -> None:
    """Show the pip-bootstrapper dialog for a slim frozen build.

    Blocks until the user finishes downloading or skips. Called from
    main._run_bootstrapper_if_needed() before the main window opens.
    """
    import sys
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    from nikki.ui import theme as _theme, ui_logo

    _theme.apply_app_theme(app)
    ui_logo.install(app)
    dlg = _BootstrapDialog(bootstrap_module)
    if dlg._voice_only:
        QTimer.singleShot(0, dlg._start)
    dlg.exec()
