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

_RETRY_BEAT_MS = 21_000
_RETRY_REASONS = ("spacing", "next_beat", "question_pending", "in_conversation")
_TYPING_RETRY_MS = 3_000
_QUESTION_GRACE_S = 120.0
_WELCOME_BACK_AFTER_S = 600.0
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
            deep_focus=getattr(getattr(state, "situation", None), "focus_state", None) == "deep",
            since_user_spoke_s=speech_arbiter.since_user_spoke(state),
        )

    @staticmethod
    def _prune_stale_reminder_proposals(agenda, rem_store, proposals) -> list:
        if rem_store is None or not hasattr(rem_store, "get") or not hasattr(agenda, "remove_reminders"):
            return proposals
        stale_ids: list[str] = []
        for p in proposals:
            if p.source == "reminder" and p.data.get("reminder_id"):
                rid = str(p.data["reminder_id"])
                row = rem_store.get(rid)
                if row is not None and row.get("status") != "due":
                    stale_ids.append(rid)
            elif p.source == "missed_reminders" and p.data.get("reminder_ids"):
                for mid in p.data["reminder_ids"]:
                    row = rem_store.get(str(mid))
                    if row is not None and row.get("status") != "missed":
                        stale_ids.append(str(mid))
        if stale_ids:
            agenda.remove_reminders(stale_ids)
            return agenda.pending()
        return proposals

    def _run_agenda(self, **_ignored) -> None:
        """One beat: say the brain's pick, if it has one."""
        agenda = self.worker.state.agenda
        rem_store = getattr(self.worker.state, "reminders", None)
        proposals = self._prune_stale_reminder_proposals(agenda, rem_store, agenda.pending())
        if not proposals:
            return
        agent_sigs = self._agenda_signals()
        delivery, held = character_brain.decide_next(agent_sigs, proposals)
        agenda.note_holds(held)
        if "mid_typing" in held.values():
            self._agenda_retry.start(_TYPING_RETRY_MS)
        elif any(reason in _RETRY_REASONS for reason in held.values()) and not self._agenda_retry.isActive():
            self._agenda_retry.start(_RETRY_BEAT_MS)
        if delivery is None:
            return

        candidate_rids = [
            str(p.data["reminder_id"])
            for p in delivery.proposals
            if p.source == "reminder" and p.data.get("reminder_id")
        ]
        if candidate_rids and hasattr(agenda, "mark_reminders_in_flight"):
            agenda.mark_reminders_in_flight(candidate_rids)

        handoff_started = False
        claim = None
        missed_ids = []
        active_rids: list[str] = list(candidate_rids)
        try:
            active_proposals = list(delivery.proposals)
            delivery_text = delivery.text
            delivery_thread = delivery.thread
            if rem_store is not None and hasattr(rem_store, "get"):
                filtered_proposals = []
                stale_proposals = []
                filtered_out_rids: list[str] = []
                for p in active_proposals:
                    if p.source == "reminder" and p.data.get("reminder_id"):
                        rid = str(p.data["reminder_id"])
                        row = rem_store.get(rid)
                        if row is not None and row.get("status") != "due":
                            stale_proposals.append(p)
                            filtered_out_rids.append(rid)
                            continue
                    elif p.source == "missed_reminders" and p.data.get("reminder_ids"):
                        valid_mids = [
                            str(mid)
                            for mid in p.data["reminder_ids"]
                            if (row := rem_store.get(str(mid))) is None or row.get("status") == "missed"
                        ]
                        missed_ids.extend(valid_mids)
                        if not valid_mids:
                            stale_proposals.append(p)
                            continue
                        if len(valid_mids) != len(p.data["reminder_ids"]):
                            whats_map = p.data.get("whats_by_id") or {}
                            rem_whats = [whats_map[mid] for mid in valid_mids if mid in whats_map]
                            if rem_whats:
                                listed = ", ".join(rem_whats[:3])
                                more = f" and {len(rem_whats) - 3} more" if len(rem_whats) > 3 else ""
                                delivery_text = f"While I was away, you missed: {listed}{more}."
                                new_ctx = {"what": listed, "reminder_ids": valid_mids}
                                if len(valid_mids) == 1:
                                    new_ctx["reminder_id"] = valid_mids[0]
                                delivery_thread = (threads.REMINDER_ACK, new_ctx)
                    filtered_proposals.append(p)

                if stale_proposals:
                    if hasattr(agenda, "drop_proposals"):
                        agenda.drop_proposals(stale_proposals)
                    else:
                        agenda.remove_reminders(filtered_out_rids)
                if filtered_out_rids and hasattr(agenda, "clear_reminders_in_flight"):
                    agenda.clear_reminders_in_flight(filtered_out_rids)

                if not filtered_proposals:
                    active_rids = []
                    if agenda.pending():
                        self._run_agenda()
                    return

                if len(filtered_proposals) != len(active_proposals) and any(
                    p.merge_key == "reminder" for p in filtered_proposals
                ):
                    delivery_text = character_brain.compose(
                        filtered_proposals,
                        agent_sigs.now,
                        self.worker.state.availability.last_return_at,
                    )
                    last_p = filtered_proposals[-1]
                    delivery_thread = last_p.thread
                active_proposals = filtered_proposals

            reminder_ids = [
                str(p.data["reminder_id"])
                for p in active_proposals
                if p.source == "reminder" and p.data.get("reminder_id")
            ]
            active_rids = list(reminder_ids)
            if (reminder_ids or missed_ids) and hasattr(rem_store, "claim_delivery"):
                claim = rem_store.claim_delivery(
                    reminder_ids or missed_ids, kind="normal" if reminder_ids else "missed"
                )
                if claim is None:
                    agenda.drop_proposals(active_proposals)
                    return
            agenda.delivered(active_proposals)

            cause = speech_arbiter.agenda_cause(
                active_proposals,
                agent_sigs.now,
                self.worker.state.availability.last_return_at,
            )
            verdict = self._speech_arbiter().evaluate(
                speech_arbiter.SpeechRequest(
                    kind="reply",
                    text=delivery_text,
                    source=active_proposals[0].source if active_proposals else "agenda",
                    cause=cause,
                ),
                character_brain.to_speech_signals(agent_sigs),
            )
            debug_log.log("decision", event="agenda", reason=verdict.reason, detail=delivery.reason, text=delivery_text)
            announcer = getattr(self.worker.state, "daily_announcer", None)
            log = getattr(self.worker.state, "suggestions", None)
            for proposal in active_proposals:
                if announcer is not None and hasattr(announcer, "mark_delivered") and proposal.source in ("briefing", "recap"):
                    announcer.mark_delivered(proposal.source)
                if log is not None and proposal.data.get("suggestion"):
                    log.mark_shown(proposal.data["suggestion"])
            if delivery_thread is not None:
                kind, context = delivery_thread
                ctx = dict(context)
                if kind == threads.REMINDER_ACK and reminder_ids:
                    ctx["reminder_ids"] = reminder_ids
                    if len(reminder_ids) == 1:
                        ctx["reminder_id"] = reminder_ids[0]
                self.worker.state.threads.open(kind, ctx.get("question") or delivery_text, ctx)
            if delivery.gesture == "approach" and not self._is_wandering and not self._falling:
                self._try_start_follow()

            def _finish(outcome, exc=None):
                try:
                    if claim is not None:
                        try:
                            rem_store.finish_delivery(claim, outcome, error=str(exc) if exc else None)
                        except Exception as failure:
                            # Never turn a lost completion write into a retryable speech failure.
                            debug_log.log("reminder", action="completion_failed", error=type(failure).__name__)
                            if outcome != "failed":
                                try:
                                    rem_store.finish_delivery(claim, "uncertain", error="completion_write_failed")
                                except Exception as retry_error:
                                    # The committed playing marker still fences concurrent playback.
                                    debug_log.log("reminder", action="outcome_unpersisted", error=type(retry_error).__name__)
                    elif rem_store is not None:
                        for rid in reminder_ids:
                            try:
                                if outcome == "succeeded" and hasattr(rem_store, "mark_delivered"):
                                    rem_store.mark_delivered(rid)
                                elif outcome == "failed" and hasattr(rem_store, "record_delivery_failure"):
                                    rem_store.record_delivery_failure(rid, str(exc))
                            except (KeyError, ValueError):
                                pass
                finally:
                    if reminder_ids and hasattr(agenda, "clear_reminders_in_flight"):
                        agenda.clear_reminders_in_flight(reminder_ids)

            speak_kwargs = {}
            if reminder_ids or claim is not None:
                speak_kwargs.update(on_spoken=lambda: _finish("succeeded"), on_error=lambda exc: _finish("failed", exc))
            if claim is not None:
                speak_kwargs.update(
                    before_playback=lambda: rem_store.start_playback(claim),
                    on_uncertain=lambda exc: _finish("uncertain", exc),
                )
            self._speak_unprompted(
                delivery_text,
                delivery.mood,
                reason=verdict.reason,
                **speak_kwargs,
            )
            handoff_started = True
        finally:
            if not handoff_started and claim is not None:
                try:
                    rem_store.finish_delivery(claim, "failed", error="speech_handoff_failed")
                except Exception as exc:
                    debug_log.log("reminder", action="handoff_write_failed", error=type(exc).__name__)
            if not handoff_started and active_rids and hasattr(agenda, "clear_reminders_in_flight"):
                agenda.clear_reminders_in_flight(active_rids)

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
            return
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
