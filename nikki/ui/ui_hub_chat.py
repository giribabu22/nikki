"""The Hub's Chat page: one conversation column with Nikki's replies as
bubbles, suggestion chips and a message bar, plus her voice switches."""
from __future__ import annotations

import time
from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from nikki.ui import ui_logo
from nikki.ui.ui_material import M, IconBadge, glyph_icon
from nikki.ui.ui_rows import SwitchRow, group

SUGGESTIONS = (
    ("screen", "Look at my screen", "look at my screen and tell me what you see"),
    ("flash", "PC health", "check my CPU, RAM and battery percentage"),
    ("bulb", "Weather", "what's the weather?"),
    ("music", "Play music", "play some chill study music on YouTube"),
    ("calendar", "Daily briefing", "give me my daily briefing"),
    ("emoji", "Tell a joke", "tell me a funny joke"),
)


def bubble(role: str, text: str, at: float | None = None) -> QHBoxLayout:
    mine = role == "user"
    row = QHBoxLayout()
    frame = QFrame()
    frame.setObjectName("bubbleMe" if mine else "bubbleNikki")
    frame.setMaximumWidth(640)
    inner = QVBoxLayout(frame)
    inner.setContentsMargins(16, 10, 16, 10)
    inner.setSpacing(4)
    head = QHBoxLayout()
    who = QLabel("You" if mine else "Nikki")
    who.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {'#ffffff' if mine else M['primary']};")
    head.addWidget(who)
    head.addStretch()
    soft = "#dce9ff" if mine else M["onv"]
    if at:
        when = QLabel(datetime.fromtimestamp(at).strftime("%I:%M %p").lstrip("0"))
        when.setStyleSheet(f"font-size: 11px; color: {soft};")
        head.addWidget(when)
    copy = QPushButton("Copy")
    copy.setCursor(Qt.PointingHandCursor)
    copy.setStyleSheet("QPushButton { background: transparent; padding: 0 0 0 8px; min-height: 0;"
                       f" font-size: 11px; color: {soft}; }}")

    def copied() -> None:
        QGuiApplication.clipboard().setText(text)
        copy.setText("Copied")
        QTimer.singleShot(1500, lambda: copy.setText("Copy"))

    copy.clicked.connect(copied)
    head.addWidget(copy)
    inner.addLayout(head)
    body = QLabel(text)
    body.setTextFormat(Qt.PlainText)
    body.setObjectName("bubbleText")
    body.setWordWrap(True)
    body.setTextInteractionFlags(Qt.TextSelectableByMouse)
    body.setStyleSheet(f"font-size: 14px; color: {'#ffffff' if mine else M['on']};")
    inner.addWidget(body)
    if mine:
        row.addStretch(1)
        row.addWidget(frame, 4)
    else:
        row.addWidget(frame, 4)
        row.addStretch(1)
    return row


class ChatView(QScrollArea):
    def __init__(self) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        self._list = QVBoxLayout(body)
        self._list.setContentsMargins(0, 4, 10, 4)
        self._list.setSpacing(10)
        self._list.addStretch()
        self._empty = QLabel("Nikki is ready. Say something, or type below.")
        self._empty.setObjectName("emptyState")
        self._empty.setAlignment(Qt.AlignCenter)
        self._list.addWidget(self._empty)
        self._list.addStretch()
        self.setWidget(body)
        self.verticalScrollBar().rangeChanged.connect(lambda _lo, hi: self.verticalScrollBar().setValue(hi))

    def add(self, role: str, text: str, at: float | None = None) -> None:
        if self._empty is not None:
            self._empty.hide()
            self._list.removeWidget(self._empty)
            self._empty.deleteLater()
            self._empty = None
            self._list.takeAt(self._list.count() - 1)
        self._list.addLayout(bubble(role, text, at if at is not None else time.time()))

    def texts(self) -> list[str]:
        return [label.text() for label in self.widget().findChildren(QLabel, "bubbleText")]

    def clear(self) -> None:
        while self._list.count() > 1:
            item = self._list.takeAt(1)
            _drop(item)
        if self._empty is None:
            self._empty = QLabel("Nikki is ready. Say something, or type below.")
            self._empty.setObjectName("emptyState")
            self._empty.setAlignment(Qt.AlignCenter)
            self._list.addWidget(self._empty)
            self._list.addStretch()


def _drop(item) -> None:
    if item.widget() is not None:
        item.widget().deleteLater()
    elif item.layout() is not None:
        while item.layout().count():
            _drop(item.layout().takeAt(0))


def _chip(icon: str, label: str) -> QPushButton:
    chip = QPushButton(label)
    chip.setIcon(glyph_icon(icon, M["onv"], 16))
    chip.setProperty("chip", "true")
    chip.setCursor(Qt.PointingHandCursor)
    return chip


def build(win) -> QWidget:
    page = QWidget()
    col = QVBoxLayout(page)
    col.setContentsMargins(0, 0, 10, 12)
    col.setSpacing(12)

    status = QFrame()
    status.setObjectName("card")
    sl = QHBoxLayout(status)
    sl.setContentsMargins(20, 14, 16, 14)
    sl.setSpacing(14)
    sl.addWidget(ui_logo.LogoBadge(44))
    texts = QVBoxLayout()
    texts.setSpacing(2)
    win._avatar_info_lbl = QLabel("Nikki is on your desktop")
    win._avatar_info_lbl.setObjectName("rowTitle")
    win._brain_status_lbl = QLabel("AI brain: checking…")
    win._brain_status_lbl.setObjectName("rowSub")
    win._companion_mood_lbl = QLabel("Mood: Content · Ready")
    win._companion_mood_lbl.setObjectName("rowSub")
    win._voice_status_lbl = QLabel("")
    win._voice_status_lbl.setObjectName("rowSub")
    win._voice_status_lbl.setTextFormat(Qt.PlainText)
    win._voice_status_lbl.setWordWrap(True)
    win._continuity_lbl = QLabel("")
    win._continuity_lbl.setObjectName("rowSub")
    win._continuity_lbl.setTextFormat(Qt.PlainText)
    win._continuity_lbl.setWordWrap(True)
    win._continuity_lbl.setVisible(False)
    texts.addWidget(win._avatar_info_lbl)
    texts.addWidget(win._brain_status_lbl)
    texts.addWidget(win._companion_mood_lbl)
    texts.addWidget(win._voice_status_lbl)
    texts.addWidget(win._continuity_lbl)
    sl.addLayout(texts, 1)
    win._repeat_last_btn = QPushButton("Replay")
    win._repeat_last_btn.setIcon(glyph_icon("speaker", M["primary"], 16))
    win._repeat_last_btn.setProperty("variant", "text")
    win._repeat_last_btn.setCursor(Qt.PointingHandCursor)
    win._repeat_last_btn.setToolTip("Hear Nikki's last reply again")
    win._repeat_last_btn.clicked.connect(win._repeat_last_reply)
    sl.addWidget(win._repeat_last_btn)
    clear = QPushButton("Clear")
    clear.setProperty("variant", "text")
    clear.setCursor(Qt.PointingHandCursor)
    sl.addWidget(clear)
    col.addWidget(status)

    win._mute_chk = QCheckBox()
    win._mute_chk.toggled.connect(win._on_toggle_mute)
    win._conv_mode_chk = QCheckBox()
    win._conv_mode_chk.toggled.connect(win._on_toggle_conv_mode)
    switches = group([
        SwitchRow("mute", "grey", "Mute Nikki's voice", "She shows her replies here instead", switch=win._mute_chk),
        SwitchRow("mic", "green", "Hands-free", "Keep listening after she replies", switch=win._conv_mode_chk),
    ])
    switch_box = QWidget()
    switch_box.setLayout(switches)
    switches.setContentsMargins(0, 0, 0, 0)
    col.addWidget(switch_box)

    win._chat_history = ChatView()
    clear.clicked.connect(win._chat_history.clear)
    col.addWidget(win._chat_history, 1)

    chips = QHBoxLayout()
    chips.setSpacing(8)
    for icon, label, prompt in SUGGESTIONS:
        chip = _chip(icon, label)
        chip.clicked.connect(lambda _=False, p=prompt: win._send_user_message(p))
        chips.addWidget(chip)
    chips.addStretch()
    col.addLayout(chips)

    win._pending_thread_banner = QFrame()
    win._pending_thread_banner.setObjectName("card")
    win._pending_thread_banner.setVisible(False)
    banner_l = QHBoxLayout(win._pending_thread_banner)
    banner_l.setContentsMargins(14, 8, 14, 8)
    banner_l.setSpacing(10)
    banner_l.addWidget(IconBadge("bulb", "amber", 28))
    win._pending_thread_lbl = QLabel("")
    win._pending_thread_lbl.setObjectName("rowSub")
    win._pending_thread_lbl.setTextFormat(Qt.PlainText)
    win._pending_thread_lbl.setWordWrap(True)
    banner_l.addWidget(win._pending_thread_lbl, 1)
    col.addWidget(win._pending_thread_banner)

    bar = QHBoxLayout()
    bar.setSpacing(10)
    win._chat_input = QLineEdit()
    win._chat_input.setObjectName("search")
    win._chat_input.setPlaceholderText("Message Nikki")
    win._chat_input.returnPressed.connect(win._on_send_chat)
    bar.addWidget(win._chat_input, 1)
    send = QPushButton()
    send.setObjectName("sendButton")
    send.setIcon(glyph_icon("send", M["on_primary"], 18))
    send.setAccessibleName("Send")
    send.setToolTip("Send")
    send.setCursor(Qt.PointingHandCursor)
    send.setFixedSize(44, 44)
    send.clicked.connect(win._on_send_chat)
    bar.addWidget(send)
    col.addLayout(bar)
    return page
