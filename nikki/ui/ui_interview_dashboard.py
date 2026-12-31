"""The Interview page of Nikki Hub: the live mock interview for Interview
Buddy (nikki/companion/interview.py).

Before a session: a setup card (topic / level / type / length, defaulting to
the profile) and quick starts. During one: progress through the questions,
the current question in large type with any hint Nikki gave, a live answer
panel (mic level, elapsed time, what Nikki heard), the candidate controls --
Done, More time, Hint, Skip, Pause, Repeat, Stop -- a box to type an answer
instead of speaking, and a reminder of the matching voice commands. After
it: an honest scorecard with one-click "practice again".

DashboardModel is the pure, Qt-free state (unit-tested); InterviewPage paints
it and forwards button presses to callbacks Bubble wires to the worker.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from nikki.companion.interview import LEVELS, TOPICS, TYPES
from nikki.core import profile as user_profile
from nikki.ui.ui_material import M, IconBadge, glyph_icon
from nikki.ui.ui_rows import LinkRow, Row, group, regroup, section

AUTO_TOPIC = "auto"
LENGTHS = (5, 15, 30, 60)
VOICE_COMMANDS = "Say “repeat”, “hint”, “skip”, “pause” or “stop the interview” at any time."


def build_start_phrase(topic: str, level: str, itype: str, minutes: int) -> str:
    """The spoken-style request the setup card sends to the worker, read
    back by interview.parse_config. AUTO_TOPIC leaves the topic unsaid so
    the session is planned from the profile's focus topics."""
    parts = ["start a", f"{minutes} minute", level]
    if topic and topic != AUTO_TOPIC:
        parts.append(topic)
    parts += [itype, "interview"]
    return " ".join(p for p in parts if p)


def practice_again_phrase(record: dict) -> str | None:
    """The request that replays a finished session's setup, or None."""
    if not record:
        return None
    topic = record.get("topic") or "general"
    return build_start_phrase(
        AUTO_TOPIC if topic == "general" else topic,
        record.get("level") or "intermediate",
        record.get("type") or "mixed",
        int(record.get("duration_min") or 15),
    )


def profile_hint(profile) -> str:
    """One line on what the setup card's defaults come from."""
    focus = [t for t in profile.focus_topics if t in TOPICS]
    bits = []
    if profile.default_level:
        bits.append(f"level {profile.default_level}")
    if focus:
        bits.append("focus " + ", ".join(focus))
    if profile.target_roles:
        bits.append("for " + ", ".join(profile.target_roles[:2]))
    if not bits:
        return ("No interview preferences yet. Add default_level, focus_topics and target_roles under "
                "\"interview\" in data/profile.json and \"My focus topics\" will use them.")
    return "From your profile: " + " · ".join(bits)


def _area_name(area: str | None) -> str:
    return "your projects" if area == "experience" else (area or "")


def format_elapsed(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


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
    history_titles: list[str] = field(default_factory=list)
    extension_enabled: bool = False
    summary: str | None = None
    live: bool = False
    index: int = 0
    total: int = 0
    area: str = ""
    hint: str = ""
    listening: bool = False
    paused: bool = False
    skipped: bool = False
    last_record: dict | None = None

    def on_started(self, config, recall_hint, total: int) -> None:
        areas = [a for a in dict.fromkeys(getattr(config, "areas", None) or []) if a not in ("general", config.itype)]
        if config.topic == "general" and areas:
            labels = ", ".join(_area_name(a) for a in areas)
            self.header = f"{config.level.title()} {config.itype} interview -- {labels} -- {total} questions"
        else:
            self.header = f"{config.level.title()} {config.topic} {config.itype} interview -- {total} questions"
        if recall_hint:
            self.header = f"{self.header}\n{recall_hint}"
        self.status = "Getting started..."
        self.question = ""
        self.answer = ""
        self.feedback = ""
        self.history = []
        self.history_titles = []
        self.extension_enabled = False
        self.summary = None
        self.live = True
        self.index, self.total = 0, total
        self.area = ""
        self.hint = ""
        self.listening = self.paused = self.skipped = False
        self.last_record = None

    def on_question(self, index: int, total: int, question: str, area: str | None = None) -> None:
        self.status = f"Nikki is asking question {index + 1} of {total}"
        if area and area != "general":
            self.status += f" · {_area_name(area)}"
        self.index, self.total = index, total
        self.area = area if area and area != "general" else ""
        self.question = question
        self.answer = ""
        self.feedback = ""
        self.hint = ""
        self.skipped = False
        self.extension_enabled = False
        self.listening = self.paused = False

    def on_listening(self, index: int) -> None:
        self.status = "Your turn -- go ahead, take your time."
        self.extension_enabled = False
        self.listening = True
        self.paused = False

    def on_awaiting_extension(self, index: int) -> None:
        self.status = "Want to add anything else?"
        self.extension_enabled = True
        self.listening = False

    def on_answer(self, index: int, question: str, answer: str, skipped: bool = False) -> None:
        self.skipped = skipped
        self.answer = "(skipped)" if skipped else (answer or "(no answer given)")
        self.extension_enabled = False
        self.listening = False

    def on_thinking(self, index: int) -> None:
        self.status = "Nikki is thinking that over..."
        self.extension_enabled = False
        self.listening = False

    def on_hint(self, index: int, hint: str) -> None:
        self.hint = hint
        self.status = "Here's a nudge -- answer when you're ready."
        self.listening = False

    def on_paused(self, index: int) -> None:
        self.paused = True
        self.listening = False
        self.extension_enabled = False
        self.status = "Paused -- say “ready” or press I'm ready when you want to carry on."

    def on_resumed(self, index: int) -> None:
        self.paused = False
        self.status = "Picking up where we left off..."

    def on_feedback(self, index: int, feedback: str) -> None:
        self.feedback = feedback
        self.history.append(
            f"Nikki asked: {self.question}\nYou said: {self.answer}\nNikki said: {feedback}"
        )
        title = f"Question {len(self.history)}"
        if self.area:
            title += f" · {_area_name(self.area)}"
        if self.skipped:
            title += " · skipped"
        self.history_titles.append(title)
        self.status = "Ready for the next question."

    def on_ended(self, record: dict) -> None:
        self.status = "That's a wrap."
        self.extension_enabled = False
        self.live = False
        self.listening = self.paused = False
        self.last_record = record
        score = record.get("score")
        if score is None:
            self.summary = (
                "Unscored practice session -- set NIKKI_LLM_BACKEND=local or NIKKI_LLM_API_KEY (or switch on the "
                "AI brain on the Brain page) for real scored feedback based on what you actually said."
            )
            return
        how = "scored by the AI brain" if record.get("scored_by") == "llm" else "scored on key concepts covered"
        lines = [f"Score: {score} / 100  ({how})"]
        strengths = record.get("strengths") or []
        weak_areas = record.get("weak_areas") or []
        suggestions = [s for s in record.get("suggestions") or [] if "AI brain" not in s and "NIKKI_" not in s]
        if strengths:
            lines.append("Did well on: " + ", ".join(strengths))
        if weak_areas:
            lines.append("Focus on: " + ", ".join(weak_areas))
        if suggestions:
            lines.append("Try next: " + " ".join(suggestions[:3]))
        skipped = sum(1 for s in record.get("skipped") or [] if s)
        hints = sum(int(h or 0) for h in record.get("hints") or [])
        if skipped or hints:
            lines.append(f"Skipped: {skipped} · Hints used: {hints}")
        self.summary = "\n".join(lines)

    def on_cancelled(self) -> None:
        self.status = "Stopped before any answers -- nothing saved."
        self.extension_enabled = False
        self.live = False
        self.listening = self.paused = False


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
        self._skip_requested_cb = None
        self._hint_requested_cb = None
        self._pause_requested_cb = None
        self._typed_answer_cb = None
        self._command_cb = None
        self._level_source = None
        self._listening_since: float | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 10, 16)
        layout.setSpacing(12)

        layout.addWidget(self._build_status_card())
        layout.addWidget(self._build_summary_box())
        layout.addWidget(self._build_start_box())
        layout.addWidget(self._build_live_box())

        self._history_title = section("Session timeline")
        layout.addWidget(self._history_title)
        self._history_box = QVBoxLayout()
        self._history_box.setSpacing(1)
        layout.addLayout(self._history_box)
        layout.addStretch()

        scroll.setWidget(body)
        outer.addWidget(scroll)

        for keys, slot in (
            ("Ctrl+Return", self._on_done_answering_clicked),
            ("Ctrl+M", self._on_keep_answering_clicked),
            ("Ctrl+H", self._on_hint_clicked),
            ("Ctrl+N", self._on_skip_clicked),
            ("Ctrl+P", self._on_pause_clicked),
            ("Ctrl+R", self._on_repeat_clicked),
        ):
            shortcut = QShortcut(QKeySequence(keys), self, slot)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)

        self._tick = QTimer(self)
        self._tick.setInterval(100)
        self._tick.timeout.connect(self._on_tick)
        self._refresh()

    # --- building -------------------------------------------------------

    def _build_status_card(self) -> QFrame:
        card = _card()
        sc = QHBoxLayout(card)
        sc.setContentsMargins(24, 20, 20, 20)
        sc.setSpacing(16)
        sc.addWidget(IconBadge("talk", "blue", 48))
        head_col = QVBoxLayout()
        head_col.setSpacing(6)
        self._header_label = QLabel()
        self._header_label.setObjectName("rowTitle")
        self._header_label.setWordWrap(True)
        self._status_label = QLabel()
        self._status_label.setObjectName("rowSub")
        self._status_label.setWordWrap(True)
        self._progress = QProgressBar()
        self._progress.setTextVisible(False)
        self._progress.setFixedHeight(6)
        head_col.addWidget(self._header_label)
        head_col.addWidget(self._status_label)
        head_col.addWidget(self._progress)
        sc.addLayout(head_col, 1)
        self._stop_btn = _button("Stop interview", "danger")
        self._stop_btn.setToolTip("End now -- answers so far are kept and scored")
        self._stop_btn.clicked.connect(self._on_stop_clicked)
        sc.addWidget(self._stop_btn, 0, Qt.AlignVCenter)
        return card

    def _build_summary_box(self) -> QWidget:
        self._summary_box = QWidget()
        summary_layout = QVBoxLayout(self._summary_box)
        summary_layout.setContentsMargins(0, 0, 0, 0)
        summary_layout.setSpacing(6)
        summary_layout.addWidget(section("Scorecard"))
        s_card = _card()
        s_inner = QVBoxLayout(s_card)
        s_inner.setContentsMargins(24, 18, 24, 18)
        s_inner.setSpacing(12)
        self._score_label = QLabel()
        self._score_label.setStyleSheet("font-size: 34px; font-weight: 700;")
        self._summary_label = QLabel()
        self._summary_label.setObjectName("cardBody")
        self._summary_label.setWordWrap(True)
        self._summary_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        s_inner.addWidget(self._score_label)
        s_inner.addWidget(self._summary_label)
        actions = QHBoxLayout()
        actions.setSpacing(10)
        self._again_btn = _button("Practice again", "primary", "restart")
        self._again_btn.setToolTip("Same topic, level, type and length -- with new questions")
        self._again_btn.clicked.connect(self._on_practice_again_clicked)
        weak_btn = _button("Practice my weak topic", "", "bulb")
        weak_btn.clicked.connect(lambda: self._run("practice my weak topic"))
        stats_btn = _button("My progress", "text", "chart")
        stats_btn.clicked.connect(lambda: self._run("interview stats"))
        for btn in (self._again_btn, weak_btn, stats_btn):
            actions.addWidget(btn)
        actions.addStretch()
        s_inner.addLayout(actions)
        summary_layout.addWidget(s_card)
        return self._summary_box

    def _build_start_box(self) -> QWidget:
        self._start_box = QWidget()
        start_layout = QVBoxLayout(self._start_box)
        start_layout.setContentsMargins(0, 0, 0, 0)
        start_layout.setSpacing(6)
        start_layout.addWidget(section("Set up your interview"))
        self._topic_combo = QComboBox()
        self._topic_combo.addItem("My focus topics (from profile)", AUTO_TOPIC)
        for topic in TOPICS:
            if topic != "general":
                self._topic_combo.addItem(topic, topic)
        self._level_combo = QComboBox()
        for level in LEVELS:
            self._level_combo.addItem(level.title(), level)
        self._type_combo = QComboBox()
        for itype in TYPES:
            self._type_combo.addItem(itype.title() if itype != "hr" else "HR", itype)
        self._length_combo = QComboBox()
        for minutes in LENGTHS:
            self._length_combo.addItem(f"{minutes} minutes", minutes)
        self._length_combo.setCurrentIndex(LENGTHS.index(15))
        setup_rows = []
        for icon, tone, title, combo in (
            ("bulb", "orange", "Topic", self._topic_combo),
            ("chart", "green", "Level", self._level_combo),
            ("talk", "blue", "Interview type", self._type_combo),
            ("timer", "purple", "Length", self._length_combo),
        ):
            row = Row(icon, tone, title)
            combo.setMinimumWidth(240)
            row.trail(combo)
            setup_rows.append(row)
        start_row = Row("mic", "blue", "Ready?", "")
        self._profile_hint = start_row.sub
        self._profile_hint.setWordWrap(True)
        self._profile_hint.show()
        self._start_btn = _button("Start interview", "primary", "mic")
        self._start_btn.clicked.connect(self._on_start_clicked)
        start_row.trail(self._start_btn)
        setup_rows.append(start_row)
        start_layout.addLayout(group(setup_rows))
        self._defaults_loaded = False
        self._load_profile_defaults()
        start_layout.addSpacing(6)
        start_layout.addWidget(section("Quick starts"))
        starts = []
        for icon, tone, title, sub, phrase in _STARTS:
            row = LinkRow(icon, tone, title, sub)
            row.clicked.connect(lambda _=False, p=phrase: self._run(p))
            starts.append(row)
        start_layout.addLayout(group(starts))
        return self._start_box

    def _build_live_box(self) -> QWidget:
        self._live_box = QWidget()
        live = QVBoxLayout(self._live_box)
        live.setContentsMargins(0, 0, 0, 0)
        live.setSpacing(12)

        q_card = _card()
        q_layout = QVBoxLayout(q_card)
        q_layout.setContentsMargins(24, 20, 24, 22)
        q_layout.setSpacing(10)
        q_top = QHBoxLayout()
        self._q_title = QLabel("Current question")
        self._q_title.setObjectName("cardTitle")
        q_top.addWidget(self._q_title)
        q_top.addStretch()
        self._repeat_btn = _button("Repeat", "", "speaker")
        self._repeat_btn.setProperty("small", "true")
        self._repeat_btn.setToolTip("Hear the question again (Ctrl+R)")
        self._repeat_btn.clicked.connect(self._on_repeat_clicked)
        q_top.addWidget(self._repeat_btn)
        q_layout.addLayout(q_top)
        self._question_label = QLabel()
        self._question_label.setWordWrap(True)
        self._question_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._question_label.setStyleSheet("font-size: 20px; font-weight: 600;")
        q_layout.addWidget(self._question_label)
        self._hint_label = QLabel()
        self._hint_label.setWordWrap(True)
        self._hint_label.setStyleSheet(f"color: {M['primary']}; font-style: italic;")
        q_layout.addWidget(self._hint_label)
        live.addWidget(q_card)

        a_card = _card()
        a_layout = QVBoxLayout(a_card)
        a_layout.setContentsMargins(24, 20, 24, 22)
        a_layout.setSpacing(10)
        a_top = QHBoxLayout()
        a_title = QLabel("Your answer")
        a_title.setObjectName("cardTitle")
        a_top.addWidget(a_title)
        a_top.addStretch()
        self._mic_icon = QLabel()
        self._mic_icon.setPixmap(glyph_icon("mic", M["primary"], 18).pixmap(18, 18))
        self._level_bar = QProgressBar()
        self._level_bar.setTextVisible(False)
        self._level_bar.setFixedSize(120, 6)
        self._level_bar.setRange(0, 100)
        self._timer_label = QLabel("0:00")
        self._timer_label.setObjectName("rowSub")
        for w in (self._mic_icon, self._level_bar, self._timer_label):
            a_top.addWidget(w, 0, Qt.AlignVCenter)
        a_layout.addLayout(a_top)
        self._answer_view = QTextEdit()
        self._answer_view.setReadOnly(True)
        self._answer_view.setPlaceholderText(
            "Speak your answer naturally. Pauses are fine -- you won't be cut off."
        )
        self._answer_view.setMinimumHeight(110)
        a_layout.addWidget(self._answer_view)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self._done_answering_btn = _button("Done answering", "primary", "check")
        self._done_answering_btn.setToolTip("Finish now instead of waiting for the pause (Ctrl+Enter)")
        self._done_answering_btn.clicked.connect(self._on_done_answering_clicked)
        self._keep_answering_btn = _button("More time", "", "timer")
        self._keep_answering_btn.setToolTip("Keep the mic open if it stopped too early (Ctrl+M)")
        self._keep_answering_btn.clicked.connect(self._on_keep_answering_clicked)
        self._hint_btn = _button("Hint", "", "bulb")
        self._hint_btn.setToolTip("A nudge in the right direction, not the answer (Ctrl+H)")
        self._hint_btn.clicked.connect(self._on_hint_clicked)
        self._skip_btn = _button("Skip", "", "chevron")
        self._skip_btn.setToolTip("Move on to the next question (Ctrl+N)")
        self._skip_btn.clicked.connect(self._on_skip_clicked)
        self._pause_btn = _button("Pause", "text", "timer")
        self._pause_btn.setToolTip("Take a break -- Nikki waits until you're ready (Ctrl+P)")
        self._pause_btn.clicked.connect(self._on_pause_clicked)
        for btn in (self._done_answering_btn, self._keep_answering_btn, self._hint_btn, self._skip_btn):
            btn_row.addWidget(btn)
        btn_row.addStretch()
        btn_row.addWidget(self._pause_btn)
        a_layout.addLayout(btn_row)

        type_row = QHBoxLayout()
        type_row.setSpacing(8)
        self._typed_input = QLineEdit()
        self._typed_input.setPlaceholderText("Mic giving you trouble? Type your answer here and press Enter")
        self._typed_input.returnPressed.connect(self._on_send_typed_clicked)
        self._send_typed_btn = _button("Send", "", "send")
        self._send_typed_btn.clicked.connect(self._on_send_typed_clicked)
        type_row.addWidget(self._typed_input, 1)
        type_row.addWidget(self._send_typed_btn)
        a_layout.addLayout(type_row)
        live.addWidget(a_card)

        self._feedback_label = QLabel()
        self._feedback_label.setObjectName("rowSub")
        self._feedback_label.setWordWrap(True)
        live.addWidget(self._feedback_label)

        tips = Row("mic", "gold", "Talk to Nikki hands-free", VOICE_COMMANDS
                   + " For stories, try Situation, Task, Action, Result.")
        tips.sub.setWordWrap(True)
        live.addLayout(group([tips]))
        return self._live_box

    # --- wiring -----------------------------------------------------------

    def _run(self, phrase: str | None) -> None:
        if phrase and self._command_cb is not None:
            self._command_cb(phrase)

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

    def set_skip_requested_callback(self, callback) -> None:
        self._skip_requested_cb = callback

    def set_hint_requested_callback(self, callback) -> None:
        self._hint_requested_cb = callback

    def set_pause_requested_callback(self, callback) -> None:
        self._pause_requested_cb = callback

    def set_typed_answer_callback(self, callback) -> None:
        self._typed_answer_cb = callback

    def set_level_source(self, source) -> None:
        """`source()` -> current mic level, 0..1 (LevelMeter.level)."""
        self._level_source = source

    def _load_profile_defaults(self) -> None:
        """Re-read the profile so edits show up without a restart. The level
        is only defaulted once, so a level the user picked here sticks."""
        try:
            profile = user_profile.reload()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ui.ui_interview_dashboard:570", _nikki_exc)
            return
        self._profile_hint.setText(profile_hint(profile))
        if not self._defaults_loaded and profile.default_level in LEVELS:
            self._level_combo.setCurrentIndex(LEVELS.index(profile.default_level))
        self._defaults_loaded = True

    def showEvent(self, event) -> None:  # noqa: N802 (Qt override)
        super().showEvent(event)
        if not self.is_live():
            self._load_profile_defaults()

    # --- button handlers ----------------------------------------------------

    def _on_start_clicked(self) -> None:
        self._run(build_start_phrase(
            self._topic_combo.currentData(),
            self._level_combo.currentData(),
            self._type_combo.currentData(),
            self._length_combo.currentData(),
        ))

    def _on_practice_again_clicked(self) -> None:
        self._run(practice_again_phrase(self.model.last_record or {}))

    def _on_keep_answering_clicked(self) -> None:
        if not self.is_live():
            return
        if self._extend_requested_cb is not None:
            self._extend_requested_cb()
        self._status_label.setText("Time extended. Take all the time you need.")

    def _on_done_answering_clicked(self) -> None:
        if not self.is_live():
            return
        self._status_label.setText("Carrying on..." if self.model.paused else "Submitting answer...")
        if self._done_requested_cb is not None:
            self._done_requested_cb()

    def _on_repeat_clicked(self) -> None:
        if not self.is_live():
            return
        self._status_label.setText("Repeating question...")
        if self._repeat_requested_cb is not None:
            self._repeat_requested_cb()

    def _on_hint_clicked(self) -> None:
        if not self.is_live():
            return
        self._status_label.setText("Getting you a hint...")
        if self._hint_requested_cb is not None:
            self._hint_requested_cb()

    def _on_skip_clicked(self) -> None:
        if not self.is_live():
            return
        self._status_label.setText("Skipping this one...")
        if self._skip_requested_cb is not None:
            self._skip_requested_cb()

    def _on_pause_clicked(self) -> None:
        if not self.is_live() or self.model.paused:
            return
        self._status_label.setText("Pausing...")
        if self._pause_requested_cb is not None:
            self._pause_requested_cb()

    def _on_stop_clicked(self) -> None:
        self._status_label.setText("Stopping interview...")
        if self._stop_requested_cb is not None:
            self._stop_requested_cb()

    def _on_send_typed_clicked(self) -> None:
        text = self._typed_input.text().strip()
        if not text or not self.is_live():
            return
        self._typed_input.clear()
        self.model.answer = text
        self._answer_view.setPlainText(text)
        self._status_label.setText("Got your typed answer...")
        if self._typed_answer_cb is not None:
            self._typed_answer_cb(text)

    # --- painting -------------------------------------------------------------

    def is_live(self) -> bool:
        return self.model.live

    def _on_tick(self) -> None:
        if self._listening_since is not None:
            self._timer_label.setText(format_elapsed(time.monotonic() - self._listening_since))
        level = 0.0
        if self._level_source is not None:
            try:
                level = float(self._level_source() or 0.0)
            except Exception:
                level = 0.0
        self._level_bar.setValue(int(max(0.0, min(1.0, level)) * 100))

    def _refresh(self) -> None:
        m = self.model
        live = m.live
        self._header_label.setText(m.header)
        self._status_label.setText(m.status)
        self._progress.setVisible(live and m.total > 0)
        self._progress.setRange(0, max(1, m.total))
        self._progress.setValue(len(m.history))
        self._start_box.setVisible(not live)
        self._live_box.setVisible(live)
        self._stop_btn.setVisible(live)

        self._q_title.setText(
            f"Question {m.index + 1} of {m.total}" + (f" · {_area_name(m.area)}" if m.area else "")
            if m.total else "Current question"
        )
        self._question_label.setText(m.question or "Waiting for the first question...")
        self._hint_label.setText(m.hint)
        self._hint_label.setVisible(bool(m.hint))
        self._answer_view.setPlainText(m.answer)
        self._feedback_label.setText(f"Nikki: {m.feedback}" if m.feedback else "")
        self._feedback_label.setVisible(bool(m.feedback))

        answering = m.listening or m.extension_enabled
        self._done_answering_btn.setText("I'm ready" if m.paused else "Done answering")
        self._done_answering_btn.setEnabled(answering or m.paused)
        self._keep_answering_btn.setEnabled(answering)
        self._hint_btn.setEnabled(live and bool(m.question) and not m.paused)
        self._skip_btn.setEnabled(live and bool(m.question) and not m.paused)
        self._pause_btn.setEnabled(live and bool(m.question) and not m.paused)
        self._repeat_btn.setEnabled(live and bool(m.question))
        self._typed_input.setEnabled(live and not m.paused)
        self._send_typed_btn.setEnabled(live and not m.paused)

        for w in (self._mic_icon, self._level_bar, self._timer_label):
            w.setVisible(m.listening)
        if m.listening:
            if self._listening_since is None:
                self._listening_since = time.monotonic()
                self._timer_label.setText("0:00")
            if not self._tick.isActive():
                self._tick.start()
        else:
            self._listening_since = None
            self._tick.stop()

        while self._history_box.count():
            item = self._history_box.takeAt(0)
            old = item.widget()
            if old is not None:
                # Hide and detach first: deleteLater alone leaves the row
                # visible at (0, 0) over the page until the deletion runs.
                old.hide()
                old.setParent(None)
                old.deleteLater()
        rows = []
        for n, entry in enumerate(m.history, 1):
            title = m.history_titles[n - 1] if n - 1 < len(m.history_titles) else f"Question {n}"
            row = Row("", "blue", title, entry)
            row.sub.setTextInteractionFlags(Qt.TextSelectableByMouse)
            rows.append(row)
        regroup(rows)
        for row in rows:
            self._history_box.addWidget(row)
        self._history_title.setVisible(bool(rows))

        record = m.last_record or {}
        score = record.get("score")
        self._score_label.setText(f"{score} / 100" if score is not None else "")
        self._score_label.setVisible(score is not None)
        self._summary_label.setText(m.summary or "")
        self._summary_box.setVisible(bool(m.summary) and not live)
        self._again_btn.setEnabled(bool(record))

    # --- bus events -----------------------------------------------------------

    def on_interview_started(self, config, recall_hint, total, **_kw) -> None:
        self.model.on_started(config, recall_hint, total)
        self._refresh()

    def on_interview_question(self, index, total, question, area=None, **_kw) -> None:
        self.model.on_question(index, total, question, area)
        self._refresh()

    def on_interview_listening(self, index, **_kw) -> None:
        self.model.on_listening(index)
        self._refresh()

    def on_interview_awaiting_extension(self, index, **_kw) -> None:
        self.model.on_awaiting_extension(index)
        self._refresh()

    def on_interview_answer(self, index, question, answer, skipped=False, **_kw) -> None:
        self.model.on_answer(index, question, answer, skipped)
        self._refresh()

    def on_interview_thinking(self, index, **_kw) -> None:
        self.model.on_thinking(index)
        self._refresh()

    def on_interview_hint(self, index, hint, **_kw) -> None:
        self.model.on_hint(index, hint)
        self._refresh()

    def on_interview_paused(self, index, **_kw) -> None:
        self.model.on_paused(index)
        self._refresh()

    def on_interview_resumed(self, index, **_kw) -> None:
        self.model.on_resumed(index)
        self._refresh()

    def on_interview_feedback(self, index, feedback, **_kw) -> None:
        self.model.on_feedback(index, feedback)
        self._refresh()

    def on_interview_ended(self, record, **_kw) -> None:
        self.model.on_ended(record)
        self._refresh()

    def on_interview_cancelled(self, **_kw) -> None:
        self.model.on_cancelled()
        self._refresh()


_STARTS = (
    ("talk", "blue", "Interview from my profile", "15 minutes on your focus topics and projects", "start a 15 minute interview"),
    ("timer", "green", "Quick 5-minute warm-up", "Two questions to get going", "start a 5 minute interview"),
    ("bulb", "orange", "Practice my weak topic", "Questions on what you found hardest", "practice my weak topic"),
    ("history", "purple", "Revise my last interview", "A short replay of last time's setup", "revise my last interview"),
    ("chart", "green", "Interview stats", "Your scores and trend so far", "interview stats"),
)


def _button(text: str, variant: str = "", icon: str = "") -> QPushButton:
    button = QPushButton(text)
    button.setCursor(Qt.PointingHandCursor)
    if variant:
        button.setProperty("variant", variant)
    if icon:
        color = M["on_primary"] if variant == "primary" else M["primary"] if variant == "text" else M["on_sc"]
        button.setIcon(glyph_icon(icon, color, 16))
    return button


def _card() -> QFrame:
    card = QFrame()
    card.setObjectName("card")
    return card
