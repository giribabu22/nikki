"""GUI Model Downloader dialog (Phase 3): zero-terminal model setup."""
from __future__ import annotations

import threading

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from nikki.core.model_downloader import ModelDownloader


class ModelDownloaderDialog(QDialog):
    _progress_signal = Signal(str, str, int, str)
    _finished_signal = Signal(bool)

    def __init__(self, downloader: ModelDownloader | None = None, parent=None) -> None:
        super().__init__(parent)
        self.downloader = downloader or ModelDownloader()
        self.setWindowTitle("Nikki -- Download Voice & Speech Models")
        self.resize(480, 320)

        layout = QVBoxLayout(self)
        intro = QLabel(
            "Download Nikki's local speech and voice models once so you can talk "
            "offline with no terminal setup."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self._rows: dict[str, tuple[QLabel, QProgressBar]] = {}
        for spec in self.downloader.specs:
            title = QLabel(f"{spec.name} (~{spec.size_mb} MB)")
            title.setStyleSheet("font-weight: bold;")
            desc = QLabel(spec.description)
            desc.setWordWrap(True)
            bar = QProgressBar()
            bar.setRange(0, 100)
            st = self.downloader.statuses[spec.key]
            bar.setValue(st["progress"])
            status_lbl = QLabel(st["message"])
            layout.addWidget(title)
            layout.addWidget(desc)
            layout.addWidget(bar)
            layout.addWidget(status_lbl)
            self._rows[spec.key] = (status_lbl, bar)

        buttons = QHBoxLayout()
        self._download_btn = QPushButton("Download Models")
        self._download_btn.clicked.connect(self._start_downloads)
        self._close_btn = QPushButton("Done" if self.downloader.all_ready() else "Skip for Now")
        self._close_btn.clicked.connect(self.accept)
        buttons.addWidget(self._download_btn)
        buttons.addStretch(1)
        buttons.addWidget(self._close_btn)
        layout.addLayout(buttons)

        self._progress_signal.connect(self._on_progress)
        self._finished_signal.connect(self._on_finished)

    def _start_downloads(self) -> None:
        self._download_btn.setEnabled(False)
        threading.Thread(
            target=lambda: self._finished_signal.emit(
                self.downloader.download_all(on_progress=self._progress_signal.emit)
            ),
            daemon=True,
        ).start()

    def _on_progress(self, key: str, _status: str, pct: int, msg: str) -> None:
        row = self._rows.get(key)
        if row is not None:
            lbl, bar = row
            bar.setValue(pct)
            lbl.setText(msg)

    def _on_finished(self, ok: bool) -> None:
        self._download_btn.setEnabled(not ok)
        self._close_btn.setText("Continue" if ok else "Close")
