"""The Interview page of Nikki Hub: the live mock interview for Interview
Buddy (nikki/companion/interview.py) -- the current question in large type,
what Nikki heard, the candidate controls (Repeat question, I need more time,
Done answering), the session timeline and an honest closing scorecard.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from nikki.ui.ui_material import M, IconBadge, glyph_icon
from nikki.ui.ui_rows import LinkRow, Row, group, regroup, section, set_pos


@dataclass
class DashboardModel:
    """Pure state for one interview session's dashboard view -- no Qt.
    One instance is reused across a session (reset() at the start of the
    next one), so a stray late event from a just-finished session can't
    bleed into the next session's display."""

    header: str = "No interview running yet."
    status: str = "Idle"
    question: str = ""
    answer: str = ""
    feedback: str = ""
    history: list[str] = field(default_factory=list)
    extension_enabled: bool = False
    summary: str | None = None

    def on_started(self, config, recall_hint, total: int) -> None:
        self.header = f"{config.level.title()} {config.topic} {config.itype} interview -- {total} questions"
        if recall_hint:
            self.header = f"{self.header}\n{recall_hint}"
        self.status = "Getting started..."
        self.question = ""
        self.answer = ""
        self.feedback = ""
        self.history = []
        self.extension_enabled = False
        self.summary = None

    def on_question(self, index: int, total: int, question: str) -> None:
        self.status = f"Nikki is asking question {index + 1} of {total}"
        self.question = question
        self.answer = ""
        self.feedback = ""
        self.extension_enabled = False

    def on_listening(self, index: int) -> None:
        self.status = "Your turn -- go ahead, take your time."
        self.extension_enabled = False

    def on_awaiting_extension(self, index: int) -> None:
        self.status = "Want to add anything else?"
        self.extension_enabled = True

    def on_answer(self, index: int, question: str, answer: str) -> None:
        self.answer = answer or "(no answer given)"
        self.extension_enabled = False

    def on_thinking(self, index: int) -> None:
        self.status = "Nikki is thinking that over..."
        self.extension_enabled = False

    def on_feedback(self, index: int, feedback: str) -> None:
        self.feedback = feedback
        self.history.append(
            f"Nikki asked: {self.question}\nYou said: {self.answer}\nNikki said: {feedback}"
        )
        self.status = "Ready for the next question."

    def on_ended(self, record: dict) -> None:
        self.status = "That's a wrap."
        self.extension_enabled = False
        score = record.get("score")
        if score is None:
            self.summary = (
                "Unscored practice session -- set NIKKI_LLM_BACKEND=local or NIKKI_LLM_API_KEY for real "
                "scored feedback based on what you actually said."
            )
            return
        lines = [f"Score: {score} / 100"]
        strengths = record.get("strengths") or []
        weak_areas = record.get("weak_areas") or []
        if strengths:
            lines.append("Did well on: " + ", ".join(strengths))
        if weak_areas:
            lines.append("Focus on: " + ", ".join(weak_areas))
        self.summary = "\n".join(lines)


class InterviewPage(QWidget):
    """The Interview page of the Hub. Bubble builds it once and the Hub shows
    it as a page, so a live session and its history stay in the one window."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.model = DashboardModel()
        self._extend_requested_cb = None
        self._done_requested_cb = None
        self._repeat_requested_cb = None
        self._stop_requested_cb = None
        self._command_cb = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 10, 16)
        layout.setSpacing(12)

        status_card = _card()
        sc = QHBoxLayout(status_card)
        sc.setContentsMargins(24, 20, 20, 20)
        sc.setSpacing(16)
        sc.addWidget(IconBadge("talk", "blue", 48))
        head_col = QVBoxLayout()
        head_col.setSpacing(4)
        self._header_label = QLabel()
        self._header_label.setObjectName("rowTitle")
        self._header_label.setWordWrap(True)
        self._status_label = QLabel()
        self._status_label.setObjectName("rowSub")
        self._status_label.setWordWrap(True)
        head_col.addWidget(self._header_label)
        head_col.addWidget(self._status_label)
        sc.addLayout(head_col, 1)
        self._stop_btn = QPushButton("Stop interview")
        self._stop_btn.setProperty("variant", "danger")
        self._stop_btn.setCursor(Qt.PointingHandCursor)
        self._stop_btn.clicked.connect(self._on_stop_clicked)
        sc.addWidget(self._stop_btn, 0, Qt.AlignVCenter)
        layout.addWidget(status_card)

        self._start_box = QWidget()
        start_layout = QVBoxLayout(self._start_box)
        start_layout.setContentsMargins(0, 0, 0, 0)
        start_layout.setSpacing(6)
        start_layout.addWidget(section("Start practicing"))
        starts = []
        for icon, tone, title, sub, phrase in _STARTS:
            row = LinkRow(icon, tone, title, sub)
            row.clicked.connect(lambda _=False, p=phrase: self._run(p))
            starts.append(row)
        start_layout.addLayout(group(starts))
        layout.addWidget(self._start_box)

        self._live_box = QWidget()
        live = QVBoxLayout(self._live_box)
        live.setContentsMargins(0, 0, 0, 0)
        live.setSpacing(12)

        q_card = _card()
        q_layout = QVBoxLayout(q_card)
        q_layout.setContentsMargins(24, 20, 24, 22)
        q_layout.setSpacing(10)
        q_top = QHBoxLayout()
        q_title = QLabel("Current question")
        q_title.setObjectName("cardTitle")
        q_top.addWidget(q_title)
        q_top.addStretch()
        self._repeat_btn = QPushButton("Repeat question")
        self._repeat_btn.setIcon(glyph_icon("speaker", M["on_sc"], 16))
        self._repeat_btn.setProperty("small", "true")
        self._repeat_btn.setCursor(Qt.PointingHandCursor)
        self._repeat_btn.clicked.connect(self._on_repeat_clicked)
        q_top.addWidget(self._repeat_btn)
        q_layout.addLayout(q_top)
        self._question_label = QLabel()
        self._question_label.setWordWrap(True)
        self._question_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._question_label.setStyleSheet("font-size: 20px; font-weight: 600;")
        q_layout.addWidget(self._question_label)
        live.addWidget(q_card)

        a_card = _card()
        a_layout = QVBoxLayout(a_card)
        a_layout.setContentsMargins(24, 20, 24, 22)
        a_layout.setSpacing(10)
        a_title = QLabel("Your answer")
        a_title.setObjectName("cardTitle")
        a_layout.addWidget(a_title)
        self._answer_view = QTextEdit()
        self._answer_view.setReadOnly(True)
        self._answer_view.setPlaceholderText(
            "Speak your answer naturally. Pauses are fine, you won't be cut off."
        )
        self._answer_view.setMinimumHeight(120)
        a_layout.addWidget(self._answer_view)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self._done_answering_btn = QPushButton("Done answering")
        self._done_answering_btn.setProperty("variant", "primary")
        self._done_answering_btn.setCursor(Qt.PointingHandCursor)
        self._done_answering_btn.setToolTip("Click when you've finished answering (Ctrl+Enter)")
        self._done_answering_btn.clicked.connect(self._on_done_answering_clicked)
        btn_row.addWidget(self._done_answering_btn)
        self._keep_answering_btn = QPushButton("I need more time")
        self._keep_answering_btn.setEnabled(False)
        self._keep_answering_btn.setCursor(Qt.PointingHandCursor)
        self._keep_answering_btn.setToolTip("Keep speaking if the mic paused")
        self._keep_answering_btn.clicked.connect(self._on_keep_answering_clicked)
        btn_row.addWidget(self._keep_answering_btn)
        btn_row.addStretch()
        a_layout.addLayout(btn_row)
        live.addWidget(a_card)

        tip = Row("bulb", "gold", "Take a breath before you answer",
                  "A three second pause is fine. Try Situation, Task, Action, Result.")
        set_pos(tip, 0, 1)
        live.addWidget(tip)
        layout.addWidget(self._live_box)

        self._summary_box = QWidget()
        summary_layout = QVBoxLayout(self._summary_box)
        summary_layout.setContentsMargins(0, 0, 0, 0)
        summary_layout.setSpacing(6)
        summary_layout.addWidget(section("Scorecard"))
        s_card = _card()
        s_inner = QVBoxLayout(s_card)
        s_inner.setContentsMargins(24, 18, 24, 18)
        self._summary_label = QLabel()
        self._summary_label.setObjectName("cardBody")
        self._summary_label.setWordWrap(True)
        s_inner.addWidget(self._summary_label)
        summary_layout.addWidget(s_card)
        layout.addWidget(self._summary_box)

        self._feedback_label = QLabel()
        self._feedback_label.setObjectName("rowSub")
        self._feedback_label.setWordWrap(True)
        layout.addWidget(self._feedback_label)

        self._history_title = section("Session timeline")
        layout.addWidget(self._history_title)
        self._history_box = QVBoxLayout()
        self._history_box.setSpacing(1)
        layout.addLayout(self._history_box)
        layout.addStretch()

        scroll.setWidget(body)
        outer.addWidget(scroll)

        for keys, slot in (("Ctrl+Return", self._on_done_answering_clicked), ("Space", self._on_space_pressed)):
            shortcut = QShortcut(QKeySequence(keys), self, slot)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
        self._refresh()

    def _run(self, phrase: str) -> None:
        if self._command_cb is not None:
            self._command_cb(phrase)

    def _on_space_pressed(self) -> None:
        if self._keep_answering_btn.isEnabled():
            self._on_keep_answering_clicked()

    def set_command_callback(self, callback) -> None:
        self._command_cb = callback

    def set_extend_requested_callback(self, callback) -> None:
        self._extend_requested_cb = callback

    def set_done_requested_callback(self, callback) -> None:
        self._done_requested_cb = callback

    def set_repeat_requested_callback(self, callback) -> None:
        self._repeat_requested_cb = callback

    def set_stop_requested_callback(self, callback) -> None:
        self._stop_requested_cb = callback

    def _on_keep_answering_clicked(self) -> None:
        if self._extend_requested_cb is not None:
            self._extend_requested_cb()
        self._status_label.setText("Time extended. Take all the time you need.")

    def _on_done_answering_clicked(self) -> None:
        self._status_label.setText("Submitting answer...")
        if self._done_requested_cb is not None:
            self._done_requested_cb()

    def _on_repeat_clicked(self) -> None:
        self._status_label.setText("Repeating question...")
        if self._repeat_requested_cb is not None:
            self._repeat_requested_cb()

    def _on_stop_clicked(self) -> None:
        self._status_label.setText("Stopping interview...")
        if self._stop_requested_cb is not None:
            self._stop_requested_cb()

    def is_live(self) -> bool:
        status = self.model.status.lower()
        return status != "idle" and "wrap" not in status and "stopped" not in status

    def _refresh(self) -> None:
        m = self.model
        live = self.is_live()
        self._header_label.setText(m.header)
        self._status_label.setText(m.status)
        self._start_box.setVisible(not live)
        self._live_box.setVisible(live or bool(m.question))
        self._question_label.setText(m.question or "Waiting for the first question...")
        self._answer_view.setPlainText(m.answer)
        self._feedback_label.setText(f"Last transition: {m.feedback}" if m.feedback else "")
        self._feedback_label.setVisible(bool(m.feedback))

        status = m.status.lower()
        is_answering = m.extension_enabled or "your turn" in status or "listening" in status or "want to add" in status
        self._keep_answering_btn.setEnabled(is_answering)
        self._done_answering_btn.setEnabled(is_answering)
        self._repeat_btn.setEnabled(live)
        self._stop_btn.setVisible(live)

        while self._history_box.count():
            item = self._history_box.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        rows = []
        for n, entry in enumerate(m.history, 1):
            lines = entry.split("\n")
            row = Row("", "blue", f"Question {n}", "\n".join(lines))
            row.sub.setTextInteractionFlags(Qt.TextSelectableByMouse)
            rows.append(row)
        regroup(rows)
        for row in rows:
            self._history_box.addWidget(row)
        self._history_title.setVisible(bool(rows))
        self._summary_label.setText(m.summary or "")
        self._summary_box.setVisible(bool(m.summary))

    def on_interview_started(self, config, recall_hint, total) -> None:
        self.model.on_started(config, recall_hint, total)
        self._refresh()

    def on_interview_question(self, index, total, question) -> None:
        self.model.on_question(index, total, question)
        self._refresh()

    def on_interview_listening(self, index) -> None:
        self.model.on_listening(index)
        self._refresh()

    def on_interview_awaiting_extension(self, index) -> None:
        self.model.on_awaiting_extension(index)
        self._refresh()

    def on_interview_answer(self, index, question, answer) -> None:
        self.model.on_answer(index, question, answer)
        self._refresh()

    def on_interview_thinking(self, index) -> None:
        self.model.on_thinking(index)
        self._refresh()

    def on_interview_feedback(self, index, feedback) -> None:
        self.model.on_feedback(index, feedback)
        self._refresh()

    def on_interview_ended(self, record) -> None:
        self.model.on_ended(record)
        self._refresh()

    def on_interview_cancelled(self) -> None:
        self.model.status = "Stopped before any answers -- nothing saved."
        self.model.extension_enabled = False
        self._refresh()


_STARTS = (
    ("talk", "blue", "Start a 15 minute interview", "Nikki asks, you answer out loud", "start a 15 minute interview"),
    ("bulb", "orange", "Practice my weak topic", "Questions on what you found hardest", "practice my weak topic"),
    ("history", "purple", "Revise my last interview", "Go over the questions from last time", "revise my last interview"),
    ("chart", "green", "Interview stats", "Your scores so far", "interview stats"),
)


def _card() -> QFrame:
    card = QFrame()
    card.setObjectName("card")
    return card
