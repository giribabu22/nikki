"""Interactive UI Confirmation Dialog for High-Risk MCP Operations in Nikki.
Provides visual confirmation cards for destructive system actions (process termination, bulk file operations).
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from nikki.ui import theme


class InteractiveConfirmationDialog(QDialog):
    """Visual confirmation card for Risk.HIGH operations."""

    def __init__(
        self,
        title: str,
        message: str,
        details: Optional[Dict[str, Any]] = None,
        is_destructive: bool = True,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(440)
        self.setModal(True)
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)

        self._title = title
        self._message = message
        self._details = details or {}
        self._is_destructive = is_destructive
        self.confirmed = False

        self._setup_ui()

    def _setup_ui(self) -> None:
        pal = theme.current()

        btn_confirm_bg = "#d32f2f" if self._is_destructive else pal.accent
        btn_confirm_hover = "#b71c1c" if self._is_destructive else pal.control_hover

        self.setStyleSheet(
            f"QDialog {{ background-color: {pal.surface_alt}; color: {pal.text}; font-family: 'Segoe UI', sans-serif; }}"
            f"QFrame.detailCard {{ background-color: {pal.surface}; border: 1px solid {pal.border}; border-radius: 8px; padding: 12px; }}"
            f"QPushButton.cancelBtn {{ background-color: {pal.control}; color: {pal.text}; border: 1px solid {pal.border}; border-radius: 6px; padding: 8px 18px; font-weight: 500; }}"
            f"QPushButton.cancelBtn:hover {{ background-color: {pal.control_hover}; }}"
            f"QPushButton.confirmBtn {{ background-color: {btn_confirm_bg}; color: white; border: none; border-radius: 6px; padding: 8px 18px; font-weight: 600; }}"
            f"QPushButton.confirmBtn:hover {{ background-color: {btn_confirm_hover}; }}"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)

        # Header with icon
        header = QHBoxLayout()
        header.setSpacing(12)

        icon_label = QLabel("⚠️" if self._is_destructive else "🛡️")
        icon_label.setStyleSheet("font-size: 28px;")
        header.addWidget(icon_label)

        title_layout = QVBoxLayout()
        title_layout.setSpacing(2)

        title_lbl = QLabel(self._title)
        title_lbl.setStyleSheet(f"font-size: 16px; font-weight: bold; color: {pal.text};")
        title_layout.addWidget(title_lbl)

        sub_lbl = QLabel("Explicit user approval required")
        sub_lbl.setStyleSheet(f"font-size: 12px; color: {pal.subtext};")
        title_layout.addWidget(sub_lbl)

        header.addLayout(title_layout)
        header.addStretch()
        layout.addLayout(header)

        # Main message
        msg_label = QLabel(self._message)
        msg_label.setWordWrap(True)
        msg_label.setStyleSheet(f"font-size: 13px; color: {pal.text}; line-height: 1.4;")
        layout.addWidget(msg_label)

        # Details Card (if parameters provided)
        if self._details:
            card = QFrame()
            card.setProperty("class", "detailCard")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(12, 10, 12, 10)
            card_layout.setSpacing(6)

            for key, val in self._details.items():
                row = QHBoxLayout()
                k_lbl = QLabel(f"{key.replace('_', ' ').capitalize()}:")
                k_lbl.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {pal.subtext};")
                v_lbl = QLabel(str(val))
                v_lbl.setStyleSheet(f"font-size: 12px; color: {pal.text};")
                row.addWidget(k_lbl)
                row.addWidget(v_lbl)
                row.addStretch()
                card_layout.addLayout(row)

            layout.addWidget(card)

        # Buttons
        button_box = QHBoxLayout()
        button_box.setSpacing(10)
        button_box.addStretch()

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setProperty("class", "cancelBtn")
        cancel_btn.clicked.connect(self._on_cancel)
        button_box.addWidget(cancel_btn)

        confirm_text = "Terminate" if "kill" in self._title.lower() or "terminate" in self._title.lower() else "Approve"
        confirm_btn = QPushButton(confirm_text)
        confirm_btn.setProperty("class", "confirmBtn")
        confirm_btn.clicked.connect(self._on_confirm)
        button_box.addWidget(confirm_btn)

        layout.addLayout(button_box)

    def _on_confirm(self) -> None:
        self.confirmed = True
        self.accept()

    def _on_cancel(self) -> None:
        self.confirmed = False
        self.reject()


import threading
from PySide6.QtCore import QObject, QThread, Signal, Slot


class _ConfirmationHelper(QObject):
    _ask_signal = Signal(str, str, object, bool)

    def __init__(self) -> None:
        super().__init__()
        self._result = False
        self._event = threading.Event()
        self._ask_signal.connect(self._on_ask)

    @Slot(str, str, object, bool)
    def _on_ask(self, title: str, message: str, details: Any, is_destructive: bool) -> None:
        try:
            dlg = InteractiveConfirmationDialog(
                title=title,
                message=message,
                details=details,
                is_destructive=is_destructive,
            )
            res = dlg.exec()
            self._result = bool(res == QDialog.Accepted and dlg.confirmed)
        finally:
            self._event.set()

    def ask_from_thread(self, title: str, message: str, details: Any, is_destructive: bool, timeout: float = 60.0) -> bool:
        self._result = False
        self._event.clear()
        self._ask_signal.emit(title, message, details, is_destructive)
        if self._event.wait(timeout=timeout):
            return self._result
        return False


_helper_instance: Optional[_ConfirmationHelper] = None
_helper_lock = threading.Lock()


def _get_helper(app) -> _ConfirmationHelper:
    global _helper_instance
    with _helper_lock:
        if _helper_instance is None:
            _helper_instance = _ConfirmationHelper()
            _helper_instance.moveToThread(app.thread())
        return _helper_instance


def request_ui_confirmation(
    title: str,
    message: str,
    details: Optional[Dict[str, Any]] = None,
    is_destructive: bool = True,
) -> bool:
    """Helper to launch confirmation dialog on the Qt main loop, returning bool.
    Safe to call from any background worker thread."""
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        # Running headless / non-GUI test environment
        return True

    # If already on GUI thread, show dialog synchronously
    if app.thread() == QThread.currentThread():
        dlg = InteractiveConfirmationDialog(
            title=title,
            message=message,
            details=details,
            is_destructive=is_destructive,
        )
        res = dlg.exec()
        return res == QDialog.Accepted and dlg.confirmed

    # Called from background thread: dispatch to main thread safely
    helper = _get_helper(app)
    return helper.ask_from_thread(title, message, details, is_destructive)
