"""Bubble mixin (M2 of docs/NIKKI_MASTER_PLAN.md): the beat loop that turns
the agenda into speech.

Proactive features propose() lines to NikkiState.agenda instead of speaking
(nikki/ai/agenda.py). At each beat -- a new proposal, the 60s tick, the
user locking/unlocking or going idle/coming back, a conversation finishing
-- this asks character_brain.decide_next what, if anything, to say, then
executes it through pieces that already exist: the open question
(nikki/ai/threads.py) the line starts, the shared unprompted-speech path
(SpeechMixin._speak_unprompted), and the walk-over-to-the-cursor move for
lines that want attention. The brain decides; this only executes.

Also owns the end of a meeting: the quiet mode its start switched on goes
off again, and Nikki asks how it went.
"""
from __future__ import annotations

import time
from datetime import datetime

from PySide6.QtCore import QTimer

from nikki.ai import character_brain, session_journal, social_awareness, threads
from nikki.companion import session_watch
from nikki.core import debug_log, speech_arbiter

# A beat that held something only to space lines out looks again after
# this long, rather than leaving it for the next 60s tick.
_RETRY_BEAT_MS = 21_000
_RETRY_REASONS = ("spacing", "next_beat", "question_pending")
_TYPING_RETRY_MS = 3_000  # held only until you pause typing: look again soon
# A question Nikki asked this recently and that's still open blocks the
# next question-carrying line (character_brain's "question_pending").
_QUESTION_GRACE_S = 120.0
# An absence at least this long earns a "here's where you were" line (M3).
_WELCOME_BACK_AFTER_S = 600.0
# Events after which what may be said can have changed.
_BEAT_EVENTS = ("proposal_added", "background_tick", "session_locked", "session_woke", "idle_state", "presence_state")


class AgendaMixin:
    def _init_agenda(self) -> None:
        bus = self.worker.bus
        self._agenda_retry = QTimer(self)
        self._agenda_retry.setSingleShot(True)
        self._agenda_retry.timeout.connect(self._run_agenda)
        bus.subscribe("meeting_ended", self._on_meeting_ended)
        for event in ("session_locked", "idle_state", "presence_state"):
            bus.subscribe(event, self._maybe_welcome_back)
        for event in _BEAT_EVENTS:
            bus.subscribe(event, self._run_agenda)
        bus.subscribe("state_changed", self._on_status_for_agenda)

    def _agenda_signals(self) -> character_brain.AgentSignals:
        state = self.worker.state
        availability = state.availability
        focus_mode = self.worker.context.focus_mode
        now = time.time()
        open_question = state.threads.active(now)
        return character_brain.AgentSignals(
            now=now,
            tier_ok=self._ambient_gate_open(),
            away=availability.away,
            idle=availability.idle,
            in_meeting=bool(state.meeting),
            focus_mode=focus_mode,
            since_unprompted_s=time.monotonic() - self._last_ambient_speech_at,
            speech_factor=state.user_controls.quip_interval_factor(),
            goal=state.daily_life.current_goal,
            last_return_at=availability.last_return_at,
            chatter_ok=social_awareness.allows_chatter(focus_mode, datetime.now().hour),
            muted=state.muted,
            question_pending=open_question is not None and now - open_question.opened_at < _QUESTION_GRACE_S,
            input_quiet_s=session_watch.idle_seconds(),
        )

    def _run_agenda(self, **_ignored) -> None:
        """One beat: say the brain's pick, if it has one."""
        agenda = self.worker.state.agenda
        proposals = agenda.pending()
        if not proposals:
            return
        delivery, held = character_brain.decide_next(self._agenda_signals(), proposals)
        agenda.note_holds(held)
        if "mid_typing" in held.values():
            self._agenda_retry.start(_TYPING_RETRY_MS)
        elif any(reason in _RETRY_REASONS for reason in held.values()) and not self._agenda_retry.isActive():
            self._agenda_retry.start(_RETRY_BEAT_MS)
        if delivery is None:
            return
        cause = speech_arbiter.agenda_cause(
            list(delivery.proposals),
            time.time(),
            self.worker.state.availability.last_return_at,
        )
        verdict = self._speech_arbiter().evaluate(
            speech_arbiter.SpeechRequest(
                kind="reply",
                text=delivery.text,
                source=delivery.proposals[0].source if delivery.proposals else "agenda",
                cause=cause,
            ),
            self._speech_signals(),
        )
        debug_log.log("decision", event="agenda", reason=verdict.reason, detail=delivery.reason, text=delivery.text)
        agenda.delivered(delivery.proposals)
        log = getattr(self.worker.state, "suggestions", None)
        for proposal in delivery.proposals:
            if log is not None and proposal.data.get("suggestion"):
                log.mark_shown(proposal.data["suggestion"])
        if delivery.thread is not None:
            # Open before speaking, so even an instant tap finds the question.
            kind, context = delivery.thread
            self.worker.state.threads.open(kind, context.get("question") or delivery.text, context)
        if delivery.gesture == "approach" and not self._is_wandering and not self._falling:
            self._try_start_follow()
        self._speak_unprompted(delivery.text, delivery.mood, reason=verdict.reason)

    def _on_status_for_agenda(self, status: str) -> None:
        """A conversation or flourish just finished -- whatever it held up
        may go now."""
        if status == "idle":
            self._run_agenda()

    def _on_meeting_ended(self, text: str | None = None, **_ignored) -> None:
        state = self.worker.state
        if state.muted_by_meeting:
            state.muted = False
            state.muted_by_meeting = False
        name = text or "the meeting"
        state.agenda.propose(
            "meeting_checkin", f"How did {name} go?", 0.6, 1800.0,
            thread=(threads.MEETING_CHECKIN, {"meeting": name}),
        )

    def _maybe_welcome_back(self, **_ignored) -> None:
        """M3: back from a real absence -- remind them where they were
        (the app in front before they left, and the morning's plan) instead
        of only a generic hello. Proposed, so it follows the welcome
        reaction's greeting a beat later rather than on top of it."""
        state = self.worker.state
        availability = state.availability
        if not availability.present or availability.last_absence_s < _WELCOME_BACK_AFTER_S:
            return
        if time.time() - availability.last_return_at > 5.0:
            return  # this event isn't the return itself
        line = welcome_back_line(state.journal, availability.left_at)
        if line:
            state.agenda.propose("welcome_back", line, 0.5, 600.0, merge_key="welcome")


def welcome_back_line(journal, left_at: float) -> str | None:
    """"You were in VS Code before you stepped away, on the auth bug." --
    only from what the journal actually recorded."""
    before = [e for e in journal.recent(200, kinds=("context",)) if e.ts < left_at and e.data.get("app")]
    app = before[-1].data["app"] if before else None
    plan = session_journal.day_summary(journal, now=left_at)["plan"]
    if app and plan:
        return f"You were in {app} before you stepped away, working on {plan}."
    if app:
        return f"You were in {app} before you stepped away."
    if plan:
        return f"Still on {plan}?"
    return None
