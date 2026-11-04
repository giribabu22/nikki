"""Tests for M2's one decision for everything unprompted: nikki/ai/agenda.py
(proposals, availability) and character_brain.decide_next / hold_reason --
including the milestone's exit checks: held while locked, merged at
unlock, survives a meeting, low-value lines expire."""
import random

import pytest

from nikki.ai import character_brain, goals, threads
from nikki.ai.agenda import Agenda, Availability, compose
from nikki.ai.character_brain import AgentSignals, decide_next

T0 = 1_000_000.0


def _signals(**overrides):
    base = dict(
        now=T0, tier_ok=True, away=False, idle=False, in_meeting=False,
        focus_mode="normal", since_unprompted_s=10_000.0, speech_factor=1.0,
    )
    base.update(overrides)
    return AgentSignals(**base)


def _reminder(agenda, what, now=T0):
    return agenda.propose(
        "reminder", f"Reminder: {what}.", 0.9, 12 * 3600, now=now, merge_key="reminder",
        thread=(threads.REMINDER_ACK, {"what": what}), data={"what": what},
    )


@pytest.fixture
def agenda():
    return Agenda()


# -- exit checks -------------------------------------------------------------------


def test_held_while_locked_then_merged_at_unlock(agenda):
    _reminder(agenda, "stretch", now=T0)
    _reminder(agenda, "drink water", now=T0 + 60)
    later = T0 + 600

    delivery, held = decide_next(_signals(now=later, away=True), agenda.pending(later))
    assert delivery is None
    assert set(held.values()) == {"away"}

    delivery, held = decide_next(_signals(now=later, last_return_at=later), agenda.pending(later))
    assert delivery.text == "While you were away, you had reminders: stretch, and drink water."
    assert delivery.thread == (threads.REMINDER_ACK, {"what": "drink water"})  # "done/later" answers the last one
    assert held == {}


def test_survives_a_meeting(agenda):
    _reminder(agenda, "send the notes", now=T0)
    delivery, held = decide_next(_signals(now=T0 + 30, in_meeting=True), agenda.pending(T0 + 30))
    assert delivery is None and set(held.values()) == {"meeting"}
    delivery, _ = decide_next(_signals(now=T0 + 1800), agenda.pending(T0 + 1800))
    assert delivery.text == "Earlier, you had a reminder: send the notes."  # waited out a meeting, not an absence


def test_low_value_lines_expire_instead_of_piling_up(agenda):
    agenda.propose("habit", "Looks like Figma time!", 0.3, 600, now=T0)
    assert agenda.pending(T0 + 599) != []
    assert agenda.pending(T0 + 601) == []
    assert agenda.stats["expired"] == 1


# -- hold reasons --------------------------------------------------------------------


def test_nothing_starts_mid_conversation(agenda):
    _reminder(agenda, "stretch")
    delivery, held = decide_next(_signals(tier_ok=False), agenda.pending(T0))
    assert delivery is None and set(held.values()) == {"busy"}


def test_input_idle_still_gets_urgent_lines_but_not_the_rest(agenda):
    _reminder(agenda, "stretch")
    agenda.propose("briefing", "Good morning!", 0.7, 4 * 3600, now=T0)
    delivery, held = decide_next(_signals(idle=True), agenda.pending(T0))
    assert delivery.proposals[0].source == "reminder"
    assert set(held.values()) == {"idle"}


def test_fullscreen_is_as_quiet_as_a_meeting(agenda):
    _reminder(agenda, "stretch")
    delivery, held = decide_next(_signals(focus_mode="fullscreen"), agenda.pending(T0))
    assert delivery is None and set(held.values()) == {"fullscreen"}


def test_support_focus_lets_only_urgent_lines_through(agenda):
    agenda.propose("briefing", "Good morning!", 0.7, 4 * 3600, now=T0)
    _reminder(agenda, "stretch")
    delivery, held = decide_next(_signals(goal=goals.SUPPORT_FOCUS), agenda.pending(T0))
    assert delivery.proposals[0].source == "reminder"
    assert set(held.values()) == {"user_focused"}


def test_minimum_spacing_applies_even_to_reminders(agenda):
    _reminder(agenda, "stretch")
    delivery, held = decide_next(_signals(since_unprompted_s=5.0), agenda.pending(T0))
    assert delivery is None and set(held.values()) == {"spacing"}


def test_chatter_waits_out_the_gap_which_the_preset_scales(agenda):
    agenda.propose("habit", "Looks like Figma time!", 0.3, 600, now=T0)
    _, held = decide_next(_signals(since_unprompted_s=60.0), agenda.pending(T0))
    assert set(held.values()) == {"chatter_gap"}
    very_social = 0.3  # a chattier preset shortens the gap: 150s * 0.3 = 45s
    delivery, _ = decide_next(_signals(since_unprompted_s=60.0, speech_factor=very_social), agenda.pending(T0))
    assert delivery is not None


def test_scheduled_follow_up_waits_for_its_time(agenda):
    agenda.propose("break_return", "Welcome back.", 0.4, 3600, now=T0, delay_s=300)
    _, held = decide_next(_signals(now=T0 + 100), agenda.pending(T0 + 100))
    assert set(held.values()) == {"scheduled"}


def test_after_away_line_waits_for_an_actual_return(agenda):
    agenda.propose("break_return", "Welcome back.", 0.4, 3600, now=T0, after_away=True)
    _, held = decide_next(_signals(now=T0 + 600, last_return_at=T0 - 50), agenda.pending(T0 + 600))
    assert set(held.values()) == {"waiting_for_return"}
    delivery, _ = decide_next(_signals(now=T0 + 600, last_return_at=T0 + 500), agenda.pending(T0 + 600))
    assert delivery.text == "Welcome back."


# -- picking and merging -------------------------------------------------------------


def test_most_urgent_goes_first_and_the_rest_wait_a_beat(agenda):
    agenda.propose("milestone", "We've played 10 games!", 0.4, 86400, now=T0)
    agenda.propose("briefing", "Good morning!", 0.7, 4 * 3600, now=T0 + 1)
    delivery, held = decide_next(_signals(now=T0 + 2), agenda.pending(T0 + 2))
    assert delivery.proposals[0].source == "briefing"
    assert list(held.values()) == ["next_beat"]


def test_ties_go_to_the_oldest(agenda):
    first = agenda.propose("recap", "Recap A.", 0.65, 3600, now=T0)
    agenda.propose("long_session", "Recap B.", 0.65, 3600, now=T0 + 5)
    delivery, _ = decide_next(_signals(now=T0 + 10), agenda.pending(T0 + 10))
    assert delivery.proposals == (first,)


def test_a_fresh_single_reminder_reads_plainly():
    a = Agenda()
    p = _reminder(a, "stretch", now=T0)
    assert compose([p], T0 + 5) == "Reminder: stretch."


# -- the store -------------------------------------------------------------------------


def test_identical_line_is_not_queued_twice(agenda):
    agenda.propose("habit", "Looks like Figma time!", 0.3, 600, now=T0)
    assert agenda.propose("habit", "Looks like Figma time!", 0.3, 600, now=T0 + 1) is None
    assert len(agenda.pending(T0 + 2)) == 1


def test_stats_count_deliveries_merges_and_holds(agenda):
    a, b = _reminder(agenda, "stretch"), _reminder(agenda, "water")
    agenda.note_holds({a.pid: "away", b.pid: "away"})
    agenda.note_holds({a.pid: "away", b.pid: "away"})  # same two, a later beat: not double counted
    agenda.delivered([a, b])
    assert agenda.stats == {"proposed": 2, "delivered": 1, "merged": 1, "expired": 0, "held": 2}
    assert agenda.pending(T0) == []


def test_lines_last_hour(agenda):
    agenda.note_unprompted(now=T0 - 4000)
    agenda.note_unprompted(now=T0 - 100)
    agenda.note_unprompted(now=T0)
    assert agenda.lines_last_hour(now=T0) == 2


def test_proposal_added_is_published():
    events = []
    a = Agenda()
    a.attach_bus(type("B", (), {"publish": lambda self, n, **p: events.append((n, p))})())
    a.propose("habit", "Hi.", 0.3, 60)
    assert events == [("proposal_added", {"source": "habit"})]


# -- availability ----------------------------------------------------------------------


def test_availability_tracks_lock_idle_and_return():
    av = Availability()
    assert av.present
    av._update("locked", True, now=T0)
    assert av.away and not av.present
    av._update("locked", False, now=T0 + 600)
    assert av.present and av.last_return_at == T0 + 600
    av._update("idle", True, now=T0 + 700)
    assert not av.away and not av.present  # idle isn't certainly away
    av._update("idle", False, now=T0 + 900)
    assert av.last_return_at == T0 + 900


# -- the SUPPORT_FOCUS goal -------------------------------------------------------------


def _goal_signals(focus_mode="coding", focus_minutes=30.0):
    return goals.GoalSignals(
        hour=14, mood="content", energy=60, sleepiness=20, curiosity=70, playfulness=70,
        focus_mode=focus_mode, affection_level="best friend", idle_ticks=0, status="idle",
        dragging=False, focus_minutes=focus_minutes,
    )


def test_support_focus_wins_outright_after_25_minutes_of_coding():
    rng = random.Random(0)
    picks = {goals.pick_goal(_goal_signals(), {}, T0, rng=rng).name for _ in range(30)}
    assert picks == {goals.SUPPORT_FOCUS}


def test_support_focus_needs_the_focus_to_settle_first():
    rng = random.Random(0)
    picks = {goals.pick_goal(_goal_signals(focus_minutes=10.0), {}, T0, rng=rng).name for _ in range(30)}
    assert goals.SUPPORT_FOCUS not in picks


def test_a_second_question_waits_until_the_first_is_answered(agenda):
    checkin = agenda.propose("meeting_checkin", "How did standup go?", 0.6, 1800, now=T0,
                             thread=(threads.MEETING_CHECKIN, {"meeting": "standup"}))
    agenda.propose("milestone", "That's ten games!", 0.4, 3600, now=T0)
    delivery, held = decide_next(_signals(question_pending=True), agenda.pending(T0))
    assert delivery.proposals[0].source == "milestone"  # plain lines still go
    assert held == {checkin.pid: "question_pending"}


def test_she_waits_for_a_lull_in_your_typing():
    from nikki.ai.character_brain import TYPING_PAUSE_S, hold_reason
    agenda = Agenda()
    agenda.propose("quip", "Hey, want to take a break?", 0.3, 600.0, now=T0)
    proposal = agenda.pending(T0)[0]
    assert hold_reason(proposal, _signals(input_quiet_s=0.4)) == "mid_typing"
    assert hold_reason(proposal, _signals(input_quiet_s=TYPING_PAUSE_S + 0.1)) is None
    assert hold_reason(proposal, _signals(input_quiet_s=None)) is None  # unknown: no hold


def test_urgent_lines_do_not_wait_for_typing():
    from nikki.ai.character_brain import URGENT, hold_reason
    agenda = Agenda()
    agenda.propose("reminder", "Your meeting starts now.", URGENT, 600.0, now=T0)
    assert hold_reason(agenda.pending(T0)[0], _signals(input_quiet_s=0.1)) is None
