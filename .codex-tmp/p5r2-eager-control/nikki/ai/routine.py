"""Daily routine scheduler (Phase 7 of the living-companion roadmap).

Autonomous time-of-day behavior blocks -- wake/work/lunch/evening/night --
distinct from the manual "start my routine" voice command in commands.py
(which stays as-is; it opens apps on request, this phase is about
unprompted behavior).

RoutineScheduler reuses moods.py's *existing* hour buckets -- night,
morning, midday, evening, late_evening -- exactly the groups
moods.weights_for_hour() already draws from (same boundaries, no new
buckets invented; tests/test_routine.py pins the two partitions to each
other). On a bucket transition it publishes a "routine_transition" bus
event exactly once per boundary crossing (never per tick); subscribers
from earlier phases react -- the mood weighting already follows the hour
table, and ui.py speaks a one-line wake/sleep quip via the same
text+audio flourish as _IDLE_ANTICS. No new animation code.

Debug hook for the manual test: NIKKI_FAKE_HOUR pins the clock to a fixed
hour so mood weighting visibly shifts (and boundaries can be crossed)
without waiting for the real clock.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import os
import random
from datetime import datetime

_QUIPS = {
    "morning": ["Good morning!", "*stretches* Morning!", "Rise and shine!"],
    "midday": ["Lunchtime-ish, huh?", "Midday already.", "Keeping busy?"],
    "evening": ["Evening! Cozy hours ahead.", "*settles in* Evening time."],
    "late_evening": ["Getting late...", "*yawns* Winding down.", "Late-night hours now."],
    "night": ["Time for bed...", "*yawns* Good night.", "Nighty night!"],
}

ROUTINE_PHASES = ("morning", "lunch", "afternoon", "evening", "late_evening", "night")


@dataclass(frozen=True)
class SimulationStep:
    """One embodied action step in a daily routine or simulation playback."""

    action: str
    duration_s: float
    mood: str
    facing: int | None = None
    caption: str = ""


@dataclass(frozen=True)
class RoutinePlan:
    """Complete natural routine definition for one phase of the day."""

    phase: str
    label: str
    summary: str
    mood: str
    sleep_mode: bool
    helper_urgency: float
    helper_thread: str | None
    helper_thread_ctx: dict[str, object]
    steps: tuple[SimulationStep, ...]
    care_prompts: tuple[str, ...]
    micro_actions: tuple[SimulationStep, ...] = field(default_factory=tuple)


ROUTINE_PLANS: dict[str, RoutinePlan] = {
    "morning": RoutinePlan(
        phase="morning",
        label="Morning Warm-Up",
        summary="Wakes up gently, stretches, waves hello, takes a morning stroll, and offers helpful day-start support.",
        mood="happy",
        sleep_mode=False,
        helper_urgency=0.35,
        helper_thread="plan_today",
        helper_thread_ctx={"question": "What are we starting with today?"},
        steps=(
            SimulationStep("stretch", 2.2, "content", caption="Morning wake-up stretch"),
            SimulationStep("sim_turn_left", 1.8, "curious", caption="Looking around to greet you"),
            SimulationStep("wave", 2.0, "happy", facing=1, caption="Warm good morning wave"),
            SimulationStep("sim_walk", 2.2, "happy", facing=1, caption="Fresh morning stroll"),
            SimulationStep("sim_jump", 1.6, "excited", caption="Morning energy hop"),
        ),
        micro_actions=(
            SimulationStep("stretch", 2.0, "content", caption="Morning stretch"),
            SimulationStep("wave", 1.8, "happy", facing=1, caption="Morning wave"),
            SimulationStep("sim_walk", 2.0, "happy", caption="Short morning walk"),
            SimulationStep("sim_jump", 1.5, "excited", caption="Cheerful hop"),
        ),
        care_prompts=(
            "Good morning{name_part}! I stretched out and I'm ready for the day -- want a quick look at your tasks or some water first?",
            "Morning{name_part}! Hope you slept okay. Tell me what matters most today and I'll help keep track of it.",
            "Rise and shine{name_part}! Ready to ease into the morning together whenever you are.",
        ),
    ),
    "lunch": RoutinePlan(
        phase="lunch",
        label="Lunch Break",
        summary="Steps back from work to stretch, take a midday stroll, practice balance, sit comfortably, and gently remind you about lunch & water.",
        mood="content",
        sleep_mode=False,
        helper_urgency=0.45,
        helper_thread="break_offer",
        helper_thread_ctx={"question": "Have you stepped away for lunch and some water yet?"},
        steps=(
            SimulationStep("stretch", 2.2, "content", caption="Midday shoulder & back stretch"),
            SimulationStep("sim_walk", 2.0, "happy", facing=-1, caption="Stepping away for lunch"),
            SimulationStep("sim_balance", 2.2, "playful", caption="Light midday balance reset"),
            SimulationStep("sit", 2.5, "content", facing=1, caption="Sitting down for lunch break"),
            SimulationStep("phone", 2.2, "content", caption="Relaxing away from work tasks"),
        ),
        micro_actions=(
            SimulationStep("stretch", 2.0, "content", caption="Lunchtime stretch"),
            SimulationStep("sim_balance", 2.0, "playful", caption="Lunchtime balance reset"),
            SimulationStep("sit", 2.4, "content", caption="Quiet midday rest"),
            SimulationStep("phone", 2.0, "content", caption="Relaxed break pause"),
        ),
        care_prompts=(
            "It's lunchtime{name_part}! Have you grabbed a real bite and some water away from the keyboard yet?",
            "Halfway through the day{name_part} -- take a quiet lunch break and let your eyes rest. Want me to remind you in a bit if you're finishing something?",
            "Lunchtime check-in{name_part}: food + water + stretching your legs will make the afternoon way easier.",
        ),
    ),
    "afternoon": RoutinePlan(
        phase="afternoon",
        label="Afternoon Flow",
        summary="Stays calm and helpful through afternoon focus with gentle stretches, balance resets, and hydration care.",
        mood="curious",
        sleep_mode=False,
        helper_urgency=0.30,
        helper_thread="break_offer",
        helper_thread_ctx={"question": "Want a 5-minute afternoon stretch or water break?"},
        steps=(
            SimulationStep("stretch", 2.2, "content", caption="Mid-afternoon posture stretch"),
            SimulationStep("sim_balance", 2.0, "curious", caption="Resetting balance & focus"),
            SimulationStep("thoughtful", 2.0, "curious", caption="Checking in quietly"),
            SimulationStep("sit", 2.4, "content", caption="Settling beside your workspace"),
        ),
        micro_actions=(
            SimulationStep("stretch", 2.0, "content", caption="Quick afternoon stretch"),
            SimulationStep("sim_balance", 2.0, "curious", caption="Afternoon posture reset"),
            SimulationStep("thoughtful", 1.8, "curious", caption="Thoughtful focus check"),
        ),
        care_prompts=(
            "Afternoon check-in{name_part} -- drop your shoulders, take a sip of water, and tell me if you want help breaking down whatever you're working on.",
            "Steady afternoon pace{name_part}. I'm keeping an eye on your workspace if you need a quick breather.",
        ),
    ),
    "evening": RoutinePlan(
        phase="evening",
        label="Evening Unwind",
        summary="Unwinds for the evening with cheerful dance moves, playful ball time, soft landing, and helpful day wrap-up.",
        mood="playful",
        sleep_mode=False,
        helper_urgency=0.35,
        helper_thread="suggestion",
        helper_thread_ctx={
            "kind": "reschedule_offer",
            "suggestion": "routine_evening",
            "question": "Want me to help wrap up today's tasks or prep tomorrow?",
        },
        steps=(
            SimulationStep("stretch", 2.0, "happy", caption="Evening unwind stretch"),
            SimulationStep("sim_dance", 3.0, "excited", caption="Joyful evening unwind dance"),
            SimulationStep("ball", 2.5, "playful", caption="Playful evening break"),
            SimulationStep("sim_land_soft", 1.8, "happy", caption="Soft evening landing"),
            SimulationStep("wave", 1.8, "grateful", facing=1, caption="Warm evening check-in"),
        ),
        micro_actions=(
            SimulationStep("sim_dance", 2.8, "excited", caption="Light evening dance"),
            SimulationStep("ball", 2.2, "playful", caption="Playful evening moment"),
            SimulationStep("sim_land_soft", 1.8, "happy", caption="Gentle landing"),
            SimulationStep("stretch", 2.0, "content", caption="Evening stretch"),
        ),
        care_prompts=(
            "Evening{name_part}! Want help wrapping up today's loose ends or shifting leftover tasks to tomorrow?",
            "You did enough heavy lifting today{name_part} -- rest your eyes, grab some water, and let's unwind a little.",
            "Cozy evening hours{name_part}! Ready for a quick recap or a break whenever you are.",
        ),
    ),
    "late_evening": RoutinePlan(
        phase="late_evening",
        label="Night Wind-Down",
        summary="Slows down for the night with a sleepy stretch, gentle walk, quiet sit, and caring rest encouragement.",
        mood="sleepy",
        sleep_mode=False,
        helper_urgency=0.30,
        helper_thread="break_offer",
        helper_thread_ctx={"question": "Want to wind down for the night soon?"},
        steps=(
            SimulationStep("stretch", 2.2, "sleepy", caption="Late evening yawn & stretch"),
            SimulationStep("sim_walk", 1.8, "content", facing=1, caption="Slow wind-down walk"),
            SimulationStep("sit", 2.6, "sleepy", caption="Sitting quietly to wind down"),
            SimulationStep("thank_you", 1.8, "grateful", caption="Warm gratitude for today"),
        ),
        micro_actions=(
            SimulationStep("stretch", 2.0, "sleepy", caption="Sleepy wind-down stretch"),
            SimulationStep("sit", 2.4, "sleepy", caption="Quiet late-evening sit"),
            SimulationStep("thank_you", 1.8, "grateful", caption="Gentle warm nod"),
        ),
        care_prompts=(
            "Getting late{name_part}... let's start winding down slowly. Anything I should save or remind you of for tomorrow?",
            "Late evening check-in{name_part} -- wrap up what can wait until tomorrow and give yourself room to rest.",
        ),
    ),
    "night": RoutinePlan(
        phase="night",
        label="Night Sleep",
        summary="Yawns and checks in softly before settling into peaceful night sleep until morning or until woken.",
        mood="sleepy",
        sleep_mode=True,
        helper_urgency=0.30,
        helper_thread="break_offer",
        helper_thread_ctx={"question": "Want me to remind you to get some rest too?"},
        steps=(
            SimulationStep("stretch", 2.2, "sleepy", caption="Sleepy bedtime stretch"),
            SimulationStep("sim_turn_left", 1.6, "sleepy", caption="One last quiet look around"),
            SimulationStep("sleep", 6.0, "sleepy", caption="Sleeping peacefully for the night"),
        ),
        micro_actions=(
            SimulationStep("stretch", 2.0, "sleepy", caption="Sleepy stretch"),
            SimulationStep("sleep", 4.0, "sleepy", caption="Peaceful night sleep"),
        ),
        care_prompts=(
            "It's bedtime hours{name_part}... I'm curling up to sleep now. Don't stay up too long -- wake me anytime if you need a hand.",
            "Nighty night{name_part}. I'm going to sleep quietly here; please get some proper rest when you wrap up.",
        ),
    ),
}


def bucket_for_hour(hour: int) -> str:
    """The routine bucket for an hour of day -- the *same* boundaries as
    moods.weights_for_hour(): night 23:00-05:59, morning 06:00-10:59,
    midday 11:00-16:59, evening 17:00-20:59, late_evening 21:00-22:59.
    Deliberately mirrors moods.py rather than inventing its own buckets."""
    if hour >= 23 or hour < 6:
        return "night"
    if hour < 11:
        return "morning"
    if hour < 17:
        return "midday"
    if hour < 21:
        return "evening"
    return "late_evening"


def phase_for_hour(hour: int) -> str:
    """Fine-grained natural daily routine phase (splits midday into lunch & afternoon)."""
    h = int(hour) % 24
    if h >= 23 or h < 6:
        return "night"
    if h < 12:
        return "morning"
    if h < 14:
        return "lunch"
    if h < 17:
        return "afternoon"
    if h < 21:
        return "evening"
    return "late_evening"


def normalize_phase(name: str | None) -> str:
    """Map user-facing phase synonyms to one of ROUTINE_PHASES."""
    key = (name or "").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "morning": "morning",
        "wake": "morning",
        "wakeup": "morning",
        "wake_up": "morning",
        "lunch": "lunch",
        "lunchtime": "lunch",
        "lunch_time": "lunch",
        "noon": "lunch",
        "midday": "lunch",
        "afternoon": "afternoon",
        "siesta": "afternoon",
        "evening": "evening",
        "unwind": "evening",
        "late_evening": "late_evening",
        "wind_down": "late_evening",
        "night": "night",
        "bedtime": "night",
        "sleep": "night",
        "night_sleep": "night",
    }
    return aliases.get(key, "morning")


def routine_plan_for(phase_or_hour: str | int) -> RoutinePlan:
    """Return the RoutinePlan for a phase name or hour of day (0-23)."""
    if isinstance(phase_or_hour, int):
        phase = phase_for_hour(phase_or_hour)
    else:
        phase = normalize_phase(phase_or_hour)
    return ROUTINE_PLANS[phase]


def care_prompt_for(phase: str, *, user_name: str = "", water_today: int = 0, rng=None) -> str:
    """Return a warm, empathetic caring message tailored to the time-of-day routine."""
    rng = rng or random
    plan = routine_plan_for(phase)
    name_part = f", {user_name}" if user_name else ""
    line = rng.choice(plan.care_prompts).format(name_part=name_part)
    if plan.phase in ("lunch", "afternoon") and water_today == 0:
        line += " (No water logged yet today -- maybe grab a glass too!)"
    return line


def ambient_step_for(phase: str, *, rng=None) -> SimulationStep:
    """Pick a light natural simulation step suited to the current routine phase."""
    rng = rng or random
    plan = routine_plan_for(phase)
    pool = plan.micro_actions or plan.steps
    return rng.choice(pool)


def day_tour_steps() -> list[SimulationStep]:
    """Compressed Morning -> Lunch -> Evening -> Night Sleep choreography for interactive simulations."""
    return [
        SimulationStep("stretch", 1.8, "content", caption="Morning: Wake-up stretch"),
        SimulationStep("wave", 1.8, "happy", facing=1, caption="Morning: Good morning wave"),
        SimulationStep("sim_jump", 1.4, "excited", caption="Morning: Energized hop"),
        SimulationStep("sim_walk", 1.8, "content", facing=-1, caption="Lunch: Stepping away for lunch"),
        SimulationStep("sim_balance", 1.8, "playful", caption="Lunch: Midday balance check"),
        SimulationStep("sit", 2.0, "content", facing=1, caption="Lunch: Sitting for meal & break"),
        SimulationStep("sim_dance", 2.4, "excited", caption="Evening: Unwind dance"),
        SimulationStep("ball", 2.0, "playful", caption="Evening: Playful wind-down"),
        SimulationStep("sim_land_soft", 1.5, "happy", caption="Evening: Soft landing"),
        SimulationStep("stretch", 1.8, "sleepy", caption="Night: Sleepy bedtime yawn"),
        SimulationStep("sleep", 3.5, "sleepy", caption="Night: Peaceful sleep"),
    ]


def simulate_day_schedule(hours: tuple[int, ...] = (8, 12, 15, 18, 21, 23)) -> list[dict[str, object]]:
    """Pure simulation summary of Nikki's daily routine & actions across the day."""
    timeline: list[dict[str, object]] = []
    for raw_h in hours:
        h = int(raw_h) % 24
        plan = routine_plan_for(h)
        timeline.append(
            {
                "hour": h,
                "bucket": bucket_for_hour(h),
                "phase": plan.phase,
                "label": plan.label,
                "mood": plan.mood,
                "sleep_mode": plan.sleep_mode,
                "actions": [s.action for s in plan.steps],
                "summary": plan.summary,
                "care_prompt": plan.care_prompts[0].format(name_part=""),
            }
        )
    return timeline


def _fake_hour() -> int | None:
    """NIKKI_FAKE_HOUR debug override for the manual test: pins the clock
    to a fixed hour so mood weighting visibly shifts (and a boundary can
    be crossed on demand) instead of waiting for the real clock. Read per
    check so it can't go stale. Invalid/empty values are ignored."""
    raw = os.getenv("NIKKI_FAKE_HOUR")
    if not raw:
        return None
    try:
        return max(0, min(23, int(raw)))
    except ValueError:
        return None


def transition_quip(bucket: str) -> str:
    """A one-line wake/sleep remark for the routine bucket just entered
    (random pick). Pure so tests can drive it."""
    import random

    return random.choice(_QUIPS.get(bucket, ["*hmm*"]))


class RoutineScheduler:
    """Tracks which routine bucket the pet is in and fires one
    "routine_transition" event per boundary crossing.

    check() runs on the existing 60s background tick (no second timer).
    The first check seeds the baseline silently -- the pet simply starts
    in whatever bucket it's in -- and only real crossings publish, so a
    test feeding synthetic clock times gets exactly one event per
    boundary, never one per tick.
    """

    def __init__(self, bus=None, now_fn=None) -> None:
        self._bus = bus
        self._now_fn = now_fn
        self._last_bucket: str | None = None
        self._last_phase: str | None = None
        self._phase_claimed_on: dict[str, str] = {}

    def subscribe_to(self, bus) -> None:
        """Attach the bus (called by ui.py at startup, same as the other
        stores). RoutineScheduler only *publishes* -- no subscriptions of
        its own -- but keeps the uniform attach pattern."""
        self._bus = bus

    def _hour(self) -> int:
        if self._now_fn is not None:
            return self._now_fn()
        fake = _fake_hour()
        return fake if fake is not None else datetime.now().hour

    def current_hour(self) -> int:
        """Current hour of day (honoring now_fn and NIKKI_FAKE_HOUR)."""
        return int(self._hour()) % 24

    def current_phase(self) -> str:
        """Current fine-grained routine phase (morning/lunch/afternoon/evening/late_evening/night)."""
        return phase_for_hour(self.current_hour())

    def check_phase(self) -> str:
        """Track fine-grained routine phase and publish 'routine_phase_changed'
        when crossing between morning, lunch, afternoon, evening, late_evening, and night."""
        phase = self.current_phase()
        if phase == self._last_phase:
            return phase
        previous, self._last_phase = self._last_phase, phase
        if previous is not None and self._bus is not None:
            self._bus.publish("routine_phase_changed", from_phase=previous, to_phase=phase)
        return phase

    def claim_phase_beat(self, phase: str, day_key: str) -> bool:
        """Return True at most once per (phase, calendar day) for gentle autonomous
        routine check-ins."""
        canon = normalize_phase(phase)
        if self._phase_claimed_on.get(canon) == day_key:
            return False
        self._phase_claimed_on[canon] = day_key
        return True

    def check(self) -> str | None:
        """One tick's worth of routine logic: returns the current bucket
        and, if it changed since the last tick, publishes exactly one
        routine_transition event (payload: from_bucket/to_bucket)."""
        bucket = bucket_for_hour(self._hour())
        if bucket == self._last_bucket:
            return bucket
        previous, self._last_bucket = self._last_bucket, bucket
        if previous is not None and self._bus is not None:
            self._bus.publish("routine_transition", from_bucket=previous, to_bucket=bucket)
        return bucket
