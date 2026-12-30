"""The approval card for a consequential agent step.

Not modal: it stays on top beside the agent's browser so the user can look
at the page before answering, and it closes itself when the same approval
is answered by voice, expires, or the task stops. Values arrive already
masked (nikki/agent/approvals.py)."""
from __future__ import annotations

import math
import threading
import time
from typing import Any, Callable, Optional

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import QApplication, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from nikki.ui import ui_material as mat

_LABELS = {"site": "Site", "app": "App", "window": "Window", "action": "Action", "element": "On", "value": "Value", "sends to": "Sends to", "file": "File"}


class AgentApprovalDialog(QDialog):
    def __init__(self, req: Any, on_answer: Callable[[bool], None], clock: Callable[[], float] = time.time, parent=None) -> None:
        super().__init__(parent)
        self.req = req
        self._on_answer = on_answer
        self._clock = clock
        self.answered: Optional[bool] = None
        self.dismissed = False
        self.setObjectName("agentApproval")
        self.setWindowTitle("Nikki wants your OK")
        self.setModal(False)
        self.setWindowFlags(Qt.Tool | Qt.WindowStaysOnTopHint | Qt.WindowTitleHint | Qt.WindowCloseButtonHint)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setMinimumWidth(420)
        self._build()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(1000)
        self._tick()

    def _build(self) -> None:
        m = mat.M
        self.setStyleSheet(
            f"#agentApproval {{ background: {m['bg']}; color: {m['on']}; }}"
            f"QLabel {{ color: {m['on']}; }}"
            f"QLabel#hint, QLabel#countdown {{ color: {m['onv']}; font-size: 12px; }}"
            f"QLabel#key {{ color: {m['onv']}; font-size: 12px; font-weight: 600; }}"
            f"QFrame#details {{ background: {m['high']}; border: 1px solid {m['ov']}; border-radius: 12px; }}"
            f"QPushButton#no {{ background: {m['high']}; color: {m['on']}; border: 1px solid {m['ov']}; border-radius: 18px; padding: 8px 18px; }}"
            f"QPushButton#yes {{ background: {m['primary']}; color: {m['bg']}; border: none; border-radius: 18px; padding: 8px 18px; font-weight: 600; }}"
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(12)

        title = QLabel("Nikki wants your OK")
        title.setStyleSheet("font-size: 17px; font-weight: 600;")
        root.addWidget(title)

        self.question = QLabel(str(self.req.summary))
        self.question.setWordWrap(True)
        self.question.setStyleSheet("font-size: 14px;")
        root.addWidget(self.question)

        card = QFrame()
        card.setObjectName("details")
        grid = QGridLayout(card)
        grid.setContentsMargins(14, 10, 14, 10)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)
        self.rows: dict[str, QLabel] = {}
        for row, (key, value) in enumerate(dict(self.req.details).items()):
            k = QLabel(_LABELS.get(key, key.capitalize()))
            k.setObjectName("key")
            v = QLabel(str(value))
            v.setWordWrap(True)
            v.setTextInteractionFlags(Qt.TextSelectableByMouse)
            grid.addWidget(k, row, 0, Qt.AlignTop)
            grid.addWidget(v, row, 1)
            self.rows[key] = v
        root.addWidget(card)

        where = "app window" if "app" in dict(self.req.details) else "browser window"
        scope_note = ""
        low_summary = str(self.req.summary).lower()
        if "all drawing steps" in low_summary:
            scope_note = " Covers safe drawing steps in this window only — saving, closing, and deleting still ask."
        elif "safe actions for" in low_summary:
            scope_note = " Covers safe actions for this task only — saving, closing, deleting, paying, and submitting still ask."
        hint = QLabel(f"You can also say yes or no. Look at the {where} first if you want.{scope_note}")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        buttons = QHBoxLayout()
        self.countdown = QLabel("")
        self.countdown.setObjectName("countdown")
        buttons.addWidget(self.countdown)
        buttons.addStretch()
        self.no_button = QPushButton("Not now")
        self.no_button.setObjectName("no")
        self.no_button.clicked.connect(lambda: self._answer(False))
        self.yes_button = QPushButton("Go ahead")
        self.yes_button.setObjectName("yes")
        self.yes_button.clicked.connect(lambda: self._answer(True))
        buttons.addWidget(self.no_button)
        buttons.addWidget(self.yes_button)
        root.addLayout(buttons)

    def seconds_left(self) -> int:
        return max(0, math.ceil(float(self.req.expires_at) - float(self._clock())))

    def _tick(self) -> None:
        left = self.seconds_left()
        self.countdown.setText(f"Expires in {left} s")
        if left <= 0:
            self.dismiss()

    def _answer(self, yes: bool) -> None:
        if self.answered is not None:
            return
        self.answered = yes
        try:
            self._on_answer(yes)
        finally:
            self.dismiss()

    def dismiss(self) -> None:
        if self.dismissed:
            return
        self.dismissed = True
        self._timer.stop()
        self.close()


class _Bridge(QObject):
    show_request = Signal(object)
    close_request = Signal(str)

    def __init__(self, broker: Any) -> None:
        super().__init__()
        self.broker = broker
        self.open: dict[str, AgentApprovalDialog] = {}
        self.show_request.connect(self._show)
        self.close_request.connect(self._close)

    @Slot(object)
    def _show(self, req: Any) -> None:
        if not self.broker.is_pending(req.approval_id):
            return

        def answer(yes: bool) -> None:
            if self.broker.is_pending(req.approval_id):
                self.broker.decide(req.approval_id, yes, "dialog")

        dialog = AgentApprovalDialog(req, answer)
        dialog.destroyed.connect(lambda *_: self.open.pop(req.approval_id, None))
        self.open[req.approval_id] = dialog
        dialog.show()
        dialog.raise_()

    @Slot(str)
    def _close(self, approval_id: str) -> None:
        dialog = self.open.pop(approval_id, None)
        if dialog is not None:
            dialog.dismiss()


_bridges: dict[int, _Bridge] = {}
_lock = threading.Lock()


def _bridge_for(broker: Any) -> Optional[_Bridge]:
    app = QApplication.instance()
    if app is None:
        return None
    with _lock:
        bridge = _bridges.get(id(broker))
        if bridge is None:
            bridge = _Bridge(broker)
            bridge.moveToThread(app.thread())
            broker.add_listener(lambda approval_id, _outcome: bridge.close_request.emit(approval_id))
            _bridges[id(broker)] = bridge
        return bridge


def presenter(broker: Any) -> Callable[[Any], None]:
    def present(req: Any) -> None:
        bridge = _bridge_for(broker)
        if bridge is not None:
            bridge.show_request.emit(req)

    return present
