"""Interview Dashboard: a live, auto-opening window for Interview Buddy
(nikki/interview.py) -- the current question, the final transcribed answer
("what did it actually hear"), per-question feedback, a scrollable history
of the session so far, and an honest closing summary (a real score only
when one was actually LLM-evaluated -- never a fabricated number, see
interview._heuristic_summary).

Split the same way nikki/ui_debug_hud.py's DebugHUD keeps its content
separate from its paint code: DashboardModel below is plain Python state
with no Qt import, driven by the interview_* bus events
(nikki/interview.py's run_interview publishes them, nikki/bus.py's
EventBus delivers them queued onto the Qt main thread from whatever
thread published -- run_interview always runs on BrowserWorker's
background thread, never the GUI thread). InterviewDashboard(QDialog)
below just renders whatever DashboardModel currently holds; the model is
what tests exercise, same "logic separate from paint" split as DebugHUD.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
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
        # keeps the progress count (useful, not itself the "robotic" part)
        # but reads as someone talking to you, not a quiz-app counter.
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
        # Always reached after the extension grace window closes (whether
        # or not it was used), so this is also where "Keep Answering"
        # reliably goes back to disabled -- run_interview never publishes a
        # separate "window closed" event for the no-click case.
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


class InterviewDashboard(QDialog):
    """The live window. Constructed once (Bubble keeps a single instance,
    same lazy-singleton shape as DebugHUD) and shown/raised on
    interview_started; the user closes it manually afterward so the
    closing summary stays readable."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Nikki -- Interview Dashboard")
        self.resize(480, 560)
        self.model = DashboardModel()
        self._extend_requested_cb = None

        layout = QVBoxLayout(self)
        self._header_label = QLabel()
        self._header_label.setWordWrap(True)
        layout.addWidget(self._header_label)

        self._status_label = QLabel()
        layout.addWidget(self._status_label)

        layout.addWidget(QLabel("Question:"))
        self._question_label = QLabel()
        self._question_label.setWordWrap(True)
        layout.addWidget(self._question_label)

        layout.addWidget(QLabel("Your answer (what Nikki heard):"))
        self._answer_view = QTextEdit()
        self._answer_view.setReadOnly(True)
        self._answer_view.setMaximumHeight(80)
        layout.addWidget(self._answer_view)

        extend_row = QHBoxLayout()
        self._keep_answering_btn = QPushButton("Keep Answering")
        self._keep_answering_btn.setEnabled(False)
        self._keep_answering_btn.clicked.connect(self._on_keep_answering_clicked)
        extend_row.addWidget(self._keep_answering_btn)
        layout.addLayout(extend_row)

        layout.addWidget(QLabel("Feedback:"))
        self._feedback_label = QLabel()
        self._feedback_label.setWordWrap(True)
        layout.addWidget(self._feedback_label)

        layout.addWidget(QLabel("History:"))
        self._history_list = QListWidget()
        layout.addWidget(self._history_list)

        self._summary_label = QLabel()
        self._summary_label.setWordWrap(True)
        layout.addWidget(self._summary_label)

    def set_extend_requested_callback(self, callback) -> None:
        """`callback()` is called (no args) when "Keep Answering" is
        clicked -- Bubble wires this to state.interview_extend_event.set()
        so run_interview's extend_check_fn (polled on the worker thread)
        sees the request. The click happens on the Qt main thread; the
        event object itself is the only thing crossing threads, same
        direction-of-flow rule the rest of this app follows for
        worker<->GUI communication (bus.publish for worker->GUI, a plain
        thread-safe primitive like this Event for GUI->worker)."""
        self._extend_requested_cb = callback

    def _on_keep_answering_clicked(self) -> None:
        if self._extend_requested_cb is not None:
            self._extend_requested_cb()
        self._keep_answering_btn.setEnabled(False)

    def _refresh(self) -> None:
        m = self.model
        self._header_label.setText(m.header)
        self._status_label.setText(m.status)
        self._question_label.setText(m.question)
        self._answer_view.setPlainText(m.answer)
        self._feedback_label.setText(m.feedback)
        self._keep_answering_btn.setEnabled(m.extension_enabled)
        self._history_list.clear()
        self._history_list.addItems(m.history)
        self._summary_label.setText(m.summary or "")

    # -- bus event handlers (registered by Bubble.__init__ against
    # worker.bus.subscribe) -- each just forwards to the model then
    # repaints, so the model stays the single source of truth tests can
    # exercise without a real QDialog.
    def on_interview_started(self, config, recall_hint, total) -> None:
        self.model.on_started(config, recall_hint, total)
        self._refresh()
        self.show()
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
