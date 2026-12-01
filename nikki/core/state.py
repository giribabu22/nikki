"""Unified pet state (Phase 0 of the living-companion roadmap). One object
holds the pet's long-lived stores -- Affection, ReminderStore, the gesture
controller -- so there's a single thing to pass around instead of a growing
list of parallel state pools (the old commands.State vs. Bubble's instance
attributes). It deliberately does not reimplement any store logic; it just
owns one instance of each, plus the shared EventBus, so later phases (needs,
traits, context) can add fields here rather than reaching into ui.py.

The bus is attached by ui.py at startup (BrowserWorker sets state.bus) so
voice-command code in commands.py can publish events (e.g. game_win)
without commands.py importing the UI.
"""
from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING

from nikki.ai.affection import Affection
from nikki.ai.agenda import Agenda, Availability
from nikki.avatar.appearance import Appearance
from nikki.core.config import BREAK_INTERVAL_MIN, DATA_DIR
from nikki.ai.conversation import ConversationContext
from nikki.companion.daily import DailyAnnouncer, LaptopUptimeWatcher, SessionTracker
from nikki.ai.daily_life import DailyLifeScheduler
from nikki.ai.dialogue_quality import DialogueHistory
from nikki.ai.emotion_engine import EmotionContext, EmotionEngine
from nikki.ai.episodic_memory import EpisodicMemoryStore
from nikki.perception.accessibility import AccessibilitySettings
from nikki.perception.gestures import GestureController
from nikki.perception.hand_play import HandPlayController
from nikki.companion.interview import InterviewStore
from nikki.ai.memory import MemoryStore
from nikki.ai.mood_weighting import RecentEvents
from nikki.ai.needs import Needs
from nikki.ai.personality import Personality
from nikki.ai.reflection import ConversationReflector
from nikki.ai.relationship_memory import RelationshipMemory
from nikki.companion.notes import NotesStore
from nikki.companion.reminders import ReminderStore
from nikki.ai.routine import RoutineScheduler
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.ai.session_journal import SessionJournal
from nikki.ai.threads import ThreadStore
from nikki.mind.beliefs import BeliefStore
from nikki.mind.day_plan import PlanStore
from nikki.mind.digests import DigestStore
from nikki.mind.learning import LearningStore
from nikki.mind.projects import ProjectRegistry
from nikki.mind.suggestions import SuggestionLog
from nikki.mind.tasks import ProposedTasks
from nikki.mind.user_goals import GoalStore
from nikki.interaction.user_controls import UserControls

if TYPE_CHECKING:
    from nikki.core.bus import EventBus


class NikkiState:
    def __init__(self) -> None:
        self.muted = False
        self.accessibility = AccessibilitySettings()
        self.gestures = GestureController(state=self)
        # Pinch gestures that move/turn/resize/pose Nikki herself rather
        # than the OS cursor -- never runs alongside gestures (one camera).
        self.hand_play = HandPlayController()
        self.affection = Affection()
        self.reminders = ReminderStore()
        self.notes = NotesStore()
        self.needs = Needs()
        # Phase 2: the immutable birth chart -- traits multiply existing
        # behavior knobs (sit/wander/reversal/drag/follow) as a read-only
        # layer. Needs drift over time; Personality never changes.
        self.personality = Personality()
        # User-customizable appearance (right-click menu): manual outfit
        # accessory, size, walking speed. Read by the Bubble's paint/wander code;
        # never mutated here.
        self.appearance = Appearance()
        # Phase 3: when the sensor events (music / notification / battery_low)
        # last fired -- feeds the mood engine's second weighting pass. Named
        # recent_events (not "context") so it can't be confused with Phase 4's
        # DesktopContext, which lives on BrowserWorker, not here.
        self.recent_events = RecentEvents()
        # The one owner of what Nikki feels (nikki/ai/emotion_engine.py):
        # the baseline mood plus any caused, decaying reaction. `mood`
        # below reads through to it; every writer goes through it.
        self.emotion = EmotionEngine(context_fn=self._emotion_context)
        # Character 2.0 Phase 2's event -> mood-bias tracker, now owned by
        # the engine so one subscription feeds both layers.
        self.emotional_events = self.emotion.bias
        # Character 2.0 Phase 3: which autonomous goal (nikki/ai/goals.py) the
        # pet is currently pursuing -- re-evaluated on the same 60s tick
        # (see BrowserWorker's background_tick subscription in ui.py).
        self.daily_life = DailyLifeScheduler()
        # Character 2.0 Phase 5: one-time relationship milestones (first
        # game, first win, first compliment, ...) -- complements Affection's
        # continuous score/tier, unchanged.
        self.relationship_memory = RelationshipMemory()
        # Character 2.0 Phase 6: the other two memory categories the plan
        # calls for -- facts explicitly told to Nikki (semantic) and
        # short, auto-captured specific events (episodic). Habit memory
        # (self.memory, above) and relationship memory (above) already
        # covered the other two categories in everything but name.
        self.semantic_memory = SemanticMemoryStore()
        self.episodic_memory = EpisodicMemoryStore()
        # M1 (docs/NIKKI_MASTER_PLAN.md): the session timeline -- both sides
        # of every exchange, what Nikki did, and the context around it, fed
        # from the bus (see nikki/ai/session_journal.py).
        self.journal = SessionJournal()
        # P2.5: permanent per-day summaries of that journal (consent-gated,
        # see nikki/mind/digests.py).
        self.digests = DigestStore()
        # P3: what she thinks you're doing (inferred/confirmed beliefs) and
        # the latest situation built from the journal (nikki/mind/).
        self.beliefs = BeliefStore()
        # P6: week / month / long-term goals the user stated.
        self.goals = GoalStore()
        self.plan_store = PlanStore()
        # P5: projects the user asked her to follow (git signals, next steps).
        self.projects = ProjectRegistry()
        self.proposed_tasks = ProposedTasks()
        # P7: offers of help and how each turned out (nikki/mind/suggestions.py).
        self.suggestions = SuggestionLog()
        # P8: what the user is learning and how far (nikki/mind/learning.py).
        self.learning = LearningStore()
        self.situation = None
        # How the user last sounded (a social_cues.py cue) and when
        # (monotonic): colors the next replies for a while (llm.recent_user_tone).
        self.last_user_cue: str | None = None
        self.last_user_cue_at: float | None = None
        # M1: questions Nikki is waiting on an answer to -- the next tap is
        # heard as the answer (see nikki/ai/threads.py, commands.py).
        self.threads = ThreadStore()
        # M2: what Nikki would like to say unprompted, and whether you're
        # around to hear it -- character_brain.decide_next picks from the
        # agenda at each beat (see nikki/ui/ui_agenda.py).
        self.agenda = Agenda()
        self.availability = Availability()
        # The scheduled meeting in progress (meetings.current_meeting), set
        # on the worker's 60s tick; muted_by_meeting marks a mute that the
        # meeting's quiet mode switched on, so its end can switch it off.
        self.meeting: str | None = None
        self.muted_by_meeting = False
        # Character 2.0 Phase 11: rolling record of recently-spoken lines
        # (session-scoped) so idle chatter avoids repeating itself too
        # frequently, beyond just the single-last-line rule ui_speech.py
        # already had.
        self.dialogue_history = DialogueHistory()
        # Character 2.0 Phase 13: user-configurable speech/interaction/
        # autonomous-behavior frequency, plus the four named presets --
        # weights only, never a different character (personality/identity
        # untouched).
        self.user_controls = UserControls()
        # Phase 5: the memory engine -- append-only event log plus learned
        # habits. Subscribed to the bus and analyzed on the 60s tick by ui.py.
        self.memory = MemoryStore()
        # Interview Buddy: session history (topic/level/score/weak areas)
        # persisted across restarts so a new session can recall last time's
        # weak spots. Voice-driven, run entirely inline in commands.py --
        # no separate UI window.
        self.interviews = InterviewStore()
        # Set by the Interview Dashboard's "Keep Answering" button (Qt main
        # thread) and polled/cleared by run_interview's extend_check_fn on
        # the worker thread after each answer -- the manual half of the
        # "keep going" affordance, alongside the voice-native trailing-cue
        # check (interview._wants_to_continue) run_interview also does.
        self.interview_extend_event = threading.Event()
        self.interview_stop_event = threading.Event()
        self.interview_repeat_event = threading.Event()
        self.interview_done_event = threading.Event()
        # Phase 7: the daily routine scheduler -- tracks the hour bucket
        # (night/morning/midday/evening/late_evening, the same ones moods.py
        # uses) and fires routine_transition on boundary crossings. Its bus is
        # attached by ui.py alongside the other stores' subscriptions.
        self.routine = RoutineScheduler()
        # Daily-help: counts consecutive 60s ticks and publishes
        # break_suggested once a continuous session runs long enough --
        # the one genuinely new signal, no existing tracker to reuse.
        # Helpful pets suggest a break sooner (personality.py, previously an
        # unwired trait): the configured interval scales down toward half
        # at max Helpful, same knob-multiplier pattern as the other traits.
        self.session = SessionTracker(interval_min=BREAK_INTERVAL_MIN * self.personality.helpful_break_interval_factor())
        # Checked every tick against the CURRENT hour bucket (not routine's
        # bucket-transition event) so the briefing/recap still land the
        # same day even if the pet starts already inside the target bucket.
        self.daily_announcer = DailyAnnouncer()
        # How long the LAPTOP itself has been on (psutil.boot_time()), not
        # just this app's session -- a distinct, more insistent nudge once
        # past config.LONG_SESSION_HOURS (see LaptopUptimeWatcher's docstring).
        self.uptime_watcher = LaptopUptimeWatcher()
        # The shared app event bus, attached by ui.py once it exists.
        self.bus: EventBus | None = None
        # Set by ui.py to the app's actual quit routine (goes through the
        # same worker/browser/gesture cleanup as the tray's Quit action).
        # Stays None (and the voice command becomes a no-op beyond saying
        # goodbye) if commands.py is ever driven without that UI wired up.
        self.on_quit: Callable[[], None] | None = None
        # EMO-style additions: guard mode piggybacks on the existing opt-in
        # presence scan (never bypasses its NIKKI_PRESENCE_SCAN gate -- see
        # commands.py) rather than starting the camera itself; it's just a
        # flag the presence-transition handler checks. focus_until is a
        # timed mute (Focus/DND mode) auto-cleared on the 60s background
        # tick, same cadence as reminders -- None means no focus session is
        # active.
        self.guard_mode = False
        self.focus_until: datetime | None = None
        # Set by bubble.py's BrowserWorker to its LevelMeter -- lets a
        # multi-turn voice game (commands.py's _game_listen) drive the same
        # mic-waveform animation a tapped listen gets, instead of the pet
        # just sitting in one static pose for the whole game. None (no
        # animation, just the status flip) if driven without that UI wired up.
        self.level_meter = None
        # Multi-turn conversation: the last ~20 exchanges, persisted so
        # Nikki picks up where you left off after a restart; attached here
        # so every command handler can access it via state without needing
        # its own parameter.
        # A turn the live window permanently drops still becomes a
        # low-importance episodic memory (kind "conversation"), which is
        # exactly what llm.py's build_context() reads back as talked_about
        # -- so what was discussed survives past the 40-turn window instead
        # of vanishing with no trace.
        self.conversation = ConversationContext(
            DATA_DIR / "conversation.jsonl",
            on_turn_dropped=lambda turn: self.episodic_memory.record("conversation", turn.text, importance=0.3),
        )
        # Learns what's worth keeping from those exchanges -- interests,
        # goals, what you talked about (nikki/ai/reflection.py).
        self.reflector = ConversationReflector(self)

    @property
    def mood(self) -> str | None:
        """What Nikki feels right now -- the emotion engine's visible mood
        (None until the pet sets its startup mood)."""
        return self.emotion.mood

    @mood.setter
    def mood(self, value: str | None) -> None:
        if value is not None:
            self.emotion.set_baseline(value, reason="direct")

    def _emotion_context(self) -> EmotionContext:
        """What the emotion engine judges a reaction against, read from the
        stores that already track it -- no separate memory."""
        return EmotionContext(
            hour=datetime.now().hour,
            affection_level=self.affection.level,
            absence_s=self.availability.last_absence_s,
            traits=self.personality.traits(),
            activity=self.daily_life.current_goal,
        )

    def record_spoken(self, text: str, mood: str | None = None, priority: str | None = None) -> None:
        """tts said-listener, registered by bubble.py's BrowserWorker: every line
        Nikki speaks -- replies, ambient remarks, reminders -- joins the
        conversation history and goes out on the bus as nikki_said for the
        session journal."""
        self.conversation.add_spoken(text)
        if self.bus is not None:
            self.bus.publish("nikki_said", text=text, mood=mood, priority=priority)
            from nikki.interaction import follow_up
            if follow_up.is_question_utterance(text, self):
                self.bus.publish("question_asked", text=text, mood=mood, priority=priority)
