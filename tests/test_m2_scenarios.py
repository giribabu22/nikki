"""M2 exit-check scenarios (docs/NIKKI_MASTER_PLAN.md): a simulated stretch of
time, beat by beat, through the real Agenda and character_brain.decide_next.

Before M2 each of these sources spoke the moment it fired -- into an empty
room while the screen was locked, on top of each other when several came
due together, and into the middle of a meeting. The check here: nothing is
said while you can't hear it, related lines merge, low-value ones expire,
and the total number of unprompted lines is no higher than the number of
sources that used to speak (in practice lower).
"""
from nikki.ai import threads
from nikki.ai.agenda import Agenda, Availability
from nikki.ai.character_brain import AgentSignals, decide_next

MIN = 60.0
T0 = 1_700_000_000.0


class _Sim:
    """A beat every simulated minute; tracks when Nikki last spoke."""

    def __init__(self):
        self.agenda = Agenda()
        self.availability = Availability()
        self.in_meeting = False
        self.last_spoke = T0 - 3600.0
        self.said = []  # (minute, text)

    def beat(self, minute):
        now = T0 + minute * MIN
        signals = AgentSignals(
            now=now, tier_ok=True, away=self.availability.away, idle=self.availability.idle,
            in_meeting=self.in_meeting, focus_mode="normal", since_unprompted_s=now - self.last_spoke,
            last_return_at=self.availability.last_return_at,
        )
        delivery, held = decide_next(signals, self.agenda.pending(now))
        self.agenda.note_holds(held)
        if delivery is not None:
            self.agenda.delivered(delivery.proposals)
            self.agenda.note_unprompted(now)
            self.last_spoke = now
            self.said.append((minute, delivery.text))

    def propose(self, minute, source, text, urgency, ttl_min, **kw):
        self.agenda.propose(source, text, urgency, ttl_min * MIN, now=T0 + minute * MIN, **kw)


def _reminder(sim, minute, what):
    sim.propose(minute, "reminder", f"Reminder: {what}.", 0.9, 720, merge_key="reminder",
                thread=(threads.REMINDER_ACK, {"what": what}), data={"what": what})


def test_a_40_minute_absence_says_nothing_into_the_empty_room():
    sim = _Sim()
    sim.availability._update("locked", True, now=T0)
    for minute in range(0, 61):
        if minute == 5:
            _reminder(sim, minute, "stretch")
        if minute == 10:
            sim.propose(minute, "briefing", "Good morning! What are we starting with?", 0.7, 240)
        if minute == 15:
            sim.propose(minute, "habit", "Looks like Figma time!", 0.3, 10)
        if minute == 20:
            _reminder(sim, minute, "drink water")
        if minute == 25:
            sim.propose(minute, "routine", "Afternoon already!", 0.3, 30)
        if minute == 30:
            sim.propose(minute, "milestone", "That's our tenth game together!", 0.4, 2 * 24 * 60)
        if minute == 40:
            sim.availability._update("locked", False, now=T0 + minute * MIN)
        sim.beat(minute)

    assert [m for m, _ in sim.said if m < 40] == []  # nothing while away
    texts = [t for _, t in sim.said]
    assert texts[0] == "While you were away, you had reminders: stretch, and drink water."
    assert texts[1] == "Good morning! What are we starting with?"
    assert set(texts[2:]) == {"That's our tenth game together!", "Afternoon already!"}
    # Six sources fired; four lines, all heard. The habit line expired
    # while you were away -- it only mattered at the time.
    assert len(sim.said) == 4
    assert sim.agenda.stats["expired"] == 1
    assert sim.agenda.stats["merged"] == 1
    # One thing at a time: never two lines in the same minute.
    minutes = [m for m, _ in sim.said]
    assert minutes == sorted(set(minutes))


def test_a_reminder_due_mid_meeting_waits_for_its_end_then_the_check_in_follows():
    sim = _Sim()
    sim.in_meeting = True
    for minute in range(0, 40):
        if minute == 10:
            _reminder(sim, minute, "send the notes")
        if minute == 30:
            sim.in_meeting = False  # what ui_agenda does on meeting_ended:
            sim.propose(minute, "meeting_checkin", "How did standup go?", 0.6, 30,
                        thread=(threads.MEETING_CHECKIN, {"meeting": "standup"}))
        sim.beat(minute)

    assert [m for m, _ in sim.said if m < 30] == []
    assert sim.said[0] == (30, "Earlier, you had a reminder: send the notes.")  # you were in the meeting, not away
    assert sim.said[1] == (31, "How did standup go?")


def test_break_return_waits_for_an_actual_absence():
    sim = _Sim()
    sim.propose(0, "break_return", "Welcome back. Hope that break helped.", 0.4, 60, after_away=True)
    for minute in range(0, 10):
        sim.beat(minute)
    assert sim.said == []  # still at the desk: no "welcome back"
    sim.availability._update("idle", True, now=T0 + 10 * MIN)
    for minute in range(10, 20):
        if minute == 15:
            sim.availability._update("idle", False, now=T0 + minute * MIN)
        sim.beat(minute)
    assert sim.said == [(15, "Welcome back. Hope that break helped.")]
