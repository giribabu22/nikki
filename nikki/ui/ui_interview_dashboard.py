"""Interview Dashboard: a live, full-window studio for Interview Buddy
(nikki/companion/interview.py) -- displays the current question in large,
readable typography, live transcription of what Nikki heard, interactive
candidate controls (Repeat Question, Keep Answering, Done Answering),
a session timeline, and an honest closing scorecard.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)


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


_DASHBOARD_STYLE = """
QDialog {
    background-color: #11141c;
    color: #e2e8f0;
}
QFrame#card {
    background-color: #1a1f2c;
    border: 1px solid #283044;
    border-radius: 10px;
    padding: 14px;
}
QFrame#tipCard {
    background-color: #162438;
    border: 1px solid #1e3a5f;
    border-radius: 8px;
    padding: 10px;
}
QLabel {
    color: #cbd5e1;
}
QLabel#headerTitle {
    font-size: 20px;
    font-weight: bold;
    color: #f8fafc;
}
QLabel#statusPill {
    background-color: #243048;
    color: #60a5fa;
    font-weight: 600;
    font-size: 13px;
    padding: 6px 14px;
    border-radius: 12px;
    border: 1px solid #3b82f6;
}
QLabel#questionText {
    font-size: 17px;
    font-weight: 600;
    color: #ffffff;
    line-height: 1.4;
}
QLabel#tipText {
    font-size: 13px;
    color: #93c5fd;
}
QTextEdit {
    background-color: #0f1219;
    color: #e2e8f0;
    border: 1px solid #283044;
    border-radius: 8px;
    padding: 10px;
    font-size: 14px;
}
QListWidget {
    background-color: #0f1219;
    color: #cbd5e1;
    border: 1px solid #283044;
    border-radius: 8px;
    padding: 8px;
    font-size: 13px;
}
QListWidget::item {
    border-bottom: 1px solid #1e2536;
    padding: 10px;
    margin-bottom: 4px;
}
QPushButton {
    background-color: #2563eb;
    color: #ffffff;
    font-weight: 600;
    font-size: 13px;
    border-radius: 8px;
    padding: 9px 18px;
    border: none;
}
QPushButton:hover {
    background-color: #1d4ed8;
}
QPushButton:disabled {
    background-color: #2b3346;
    color: #64748b;
}
QPushButton#repeatBtn {
    background-color: #334155;
    color: #f1f5f9;
}
QPushButton#repeatBtn:hover {
    background-color: #475569;
}
QPushButton#doneBtn {
    background-color: #059669;
    color: #ffffff;
}
QPushButton#doneBtn:hover {
    background-color: #047857;
}
QPushButton#stopBtn {
    background-color: #451a1a;
    color: #fca5a5;
    border: 1px solid #7f1d1d;
}
QPushButton#stopBtn:hover {
    background-color: #7f1d1d;
    color: #ffffff;
}
"""


class InterviewDashboard(QDialog):
    """The full-window live mock interview studio.
    Constructed once by Bubble and shown/raised on interview_started in full window mode."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Nikki -- Mock Interview Studio")
        self.setWindowFlags(self.windowFlags() | Qt.WindowMinMaxButtonsHint)
        self.resize(1060, 720)
        self.setMinimumSize(850, 580)
        self.setStyleSheet(_DASHBOARD_STYLE)

        self.model = DashboardModel()
        self._extend_requested_cb = None
        self._done_requested_cb = None
        self._repeat_requested_cb = None
        self._stop_requested_cb = None

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(18, 16, 18, 16)
        root_layout.setSpacing(14)

        # -- Top Bar --
        top_bar = QHBoxLayout()
        header_box = QVBoxLayout()
        self._header_label = QLabel()
        self._header_label.setObjectName("headerTitle")
        self._header_label.setWordWrap(True)
        header_box.addWidget(self._header_label)

        top_bar.addLayout(header_box, stretch=1)

        self._status_label = QLabel()
        self._status_label.setObjectName("statusPill")
        self._status_label.setAlignment(Qt.AlignCenter)
        top_bar.addWidget(self._status_label)

        self._stop_btn = QPushButton("✕ Stop Interview")
        self._stop_btn.setObjectName("stopBtn")
        self._stop_btn.clicked.connect(self._on_stop_clicked)
        top_bar.addWidget(self._stop_btn)

        root_layout.addLayout(top_bar)

        # -- Main Content Splitter --
        splitter = QSplitter(Qt.Horizontal)
        splitter.setHandleWidth(8)

        # Left Column: Active Question & Answering Studio
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 6, 0)
        left_layout.setSpacing(12)

        # Question Card
        q_card = QFrame()
        q_card.setObjectName("card")
        q_card_layout = QVBoxLayout(q_card)
        q_card_layout.setSpacing(8)

        q_top_row = QHBoxLayout()
        q_badge = QLabel("CURRENT QUESTION")
        q_badge.setStyleSheet("font-size: 11px; font-weight: bold; color: #94a3b8; letter-spacing: 1px;")
        q_top_row.addWidget(q_badge)
        q_top_row.addStretch()

        self._repeat_btn = QPushButton("🔊 Repeat Question")
        self._repeat_btn.setObjectName("repeatBtn")
        self._repeat_btn.clicked.connect(self._on_repeat_clicked)
        q_top_row.addWidget(self._repeat_btn)
        q_card_layout.addLayout(q_top_row)

        self._question_label = QLabel()
        self._question_label.setObjectName("questionText")
        self._question_label.setWordWrap(True)
        q_card_layout.addWidget(self._question_label)
        left_layout.addWidget(q_card)

        # Candidate Answer Card
        a_card = QFrame()
        a_card.setObjectName("card")
        a_card_layout = QVBoxLayout(a_card)
        a_card_layout.setSpacing(8)

        a_badge = QLabel("YOUR ANSWER (TRANSCRIPT)")
        a_badge.setStyleSheet("font-size: 11px; font-weight: bold; color: #94a3b8; letter-spacing: 1px;")
        a_card_layout.addWidget(a_badge)

        self._answer_view = QTextEdit()
        self._answer_view.setReadOnly(True)
        self._answer_view.setPlaceholderText(
            "Speak your answer naturally. Take your time to think -- pauses are completely fine and you won't be cut off."
        )
        self._answer_view.setMinimumHeight(130)
        a_card_layout.addWidget(self._answer_view)

        # Action Buttons Row
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        self._done_answering_btn = QPushButton("✓ Done Answering")
        self._done_answering_btn.setObjectName("doneBtn")
        self._done_answering_btn.setToolTip("Click when you've finished answering to proceed (or press Ctrl+Enter)")
        self._done_answering_btn.clicked.connect(self._on_done_answering_clicked)
        btn_row.addWidget(self._done_answering_btn)

        self._keep_answering_btn = QPushButton("➕ Keep Answering / Need More Time")
        self._keep_answering_btn.setEnabled(False)
        self._keep_answering_btn.setToolTip("Click to keep speaking if the mic paused (or press Space)")
        self._keep_answering_btn.clicked.connect(self._on_keep_answering_clicked)
        btn_row.addWidget(self._keep_answering_btn)

        btn_row.addStretch()
        a_card_layout.addLayout(btn_row)

        left_layout.addWidget(a_card, stretch=1)

        # Confidence Tip Card
        tip_card = QFrame()
        tip_card.setObjectName("tipCard")
        tip_layout = QHBoxLayout(tip_card)
        tip_icon = QLabel("💡")
        tip_icon.setStyleSheet("font-size: 18px;")
        tip_layout.addWidget(tip_icon)
        self._tip_label = QLabel(
            "Confidence Tip: It's completely okay to pause for 3 seconds to structure your thoughts. "
            "Use STAR: Situation, Task, Action, Result. Speak steadily."
        )
        self._tip_label.setObjectName("tipText")
        self._tip_label.setWordWrap(True)
        tip_layout.addWidget(self._tip_label, stretch=1)
        left_layout.addWidget(tip_card)

        splitter.addWidget(left_widget)

        # Right Column: Timeline & Scorecard
        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(6, 0, 0, 0)
        right_layout.setSpacing(12)

        history_card = QFrame()
        history_card.setObjectName("card")
        history_layout = QVBoxLayout(history_card)
        history_layout.setSpacing(8)

        h_badge = QLabel("SESSION TIMELINE")
        h_badge.setStyleSheet("font-size: 11px; font-weight: bold; color: #94a3b8; letter-spacing: 1px;")
        history_layout.addWidget(h_badge)

        self._history_list = QListWidget()
        history_layout.addWidget(self._history_list, stretch=1)

        # Summary / Score Card
        s_badge = QLabel("EVALUATION & SCORECARD")
        s_badge.setStyleSheet("font-size: 11px; font-weight: bold; color: #94a3b8; letter-spacing: 1px;")
        history_layout.addWidget(s_badge)

        self._feedback_label = QLabel()
        self._feedback_label.setWordWrap(True)
        self._feedback_label.setStyleSheet("color: #94a3b8; font-style: italic; font-size: 12px;")
        history_layout.addWidget(self._feedback_label)

        self._summary_label = QLabel()
        self._summary_label.setWordWrap(True)
        self._summary_label.setStyleSheet("color: #f1f5f9; font-size: 13px; font-weight: 500;")
        history_layout.addWidget(self._summary_label)

        right_layout.addWidget(history_card)
        splitter.addWidget(right_widget)

        splitter.setStretchFactor(0, 6)
        splitter.setStretchFactor(1, 4)
        root_layout.addWidget(splitter, stretch=1)

        # Shortcuts
        QShortcut(QKeySequence("Ctrl+Return"), self, self._on_done_answering_clicked)
        QShortcut(QKeySequence("Space"), self, self._on_space_pressed)

    def _on_space_pressed(self) -> None:
        if self._keep_answering_btn.isEnabled():
            self._on_keep_answering_clicked()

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
        self._status_label.setText("⏱ Time extended -- take all the time you need!")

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

    def _refresh(self) -> None:
        m = self.model
        self._header_label.setText(m.header)
        self._status_label.setText(m.status)
        self._question_label.setText(m.question or "Waiting for the first question...")
        self._answer_view.setPlainText(m.answer)
        self._feedback_label.setText(f"Last transition: {m.feedback}" if m.feedback else "")

        # Enable answering controls whenever it is the candidate's turn
        is_answering = (
            m.extension_enabled
            or "your turn" in m.status.lower()
            or "listening" in m.status.lower()
            or "want to add" in m.status.lower()
        )
        self._keep_answering_btn.setEnabled(is_answering)
        self._done_answering_btn.setEnabled(is_answering)
        not_ended = "wrap" not in m.status.lower() and "stopped" not in m.status.lower()
        self._repeat_btn.setEnabled(not_ended)
        self._stop_btn.setEnabled(not_ended)

        self._history_list.clear()
        self._history_list.addItems(m.history)
        self._summary_label.setText(m.summary or "")

    def on_interview_started(self, config, recall_hint, total) -> None:
        self.model.on_started(config, recall_hint, total)
        self._refresh()
        self.showMaximized()
        self.raise_()
        self.activateWindow()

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
