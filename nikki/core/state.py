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

import queue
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
        self.hand_play = HandPlayController()
        self.affection = Affection()
        self.reminders = ReminderStore()
        self.notes = NotesStore()
        self.needs = Needs()
        self.personality = Personality()
        self.appearance = Appearance()
        self.recent_events = RecentEvents()
        self.emotion = EmotionEngine(context_fn=self._emotion_context)
        self.emotional_events = self.emotion.bias
        self.daily_life = DailyLifeScheduler()
        self.relationship_memory = RelationshipMemory()
        self.semantic_memory = SemanticMemoryStore()
        self.episodic_memory = EpisodicMemoryStore()
        self.journal = SessionJournal()
        self.digests = DigestStore()
        self.beliefs = BeliefStore()
        self.goals = GoalStore()
        self.plan_store = PlanStore()
        self.projects = ProjectRegistry()
        self.proposed_tasks = ProposedTasks()
        self.suggestions = SuggestionLog()
        self.learning = LearningStore()
        self.situation = None
        self.last_user_cue: str | None = None
        self.last_user_cue_at: float | None = None
        self.threads = ThreadStore()
        self.agenda = Agenda()
        self.availability = Availability()
        self.meeting: str | None = None
        self.muted_by_meeting = False
        self.dialogue_history = DialogueHistory()
        self.user_controls = UserControls()
        self.memory = MemoryStore()
        self.interviews = InterviewStore()
        self.interview_extend_event = threading.Event()
        self.interview_stop_event = threading.Event()
        self.interview_repeat_event = threading.Event()
        self.interview_done_event = threading.Event()
        self.interview_skip_event = threading.Event()
        self.interview_hint_event = threading.Event()
        self.interview_pause_event = threading.Event()
        self.interview_typed_answers: queue.SimpleQueue[str] = queue.SimpleQueue()
        self.routine = RoutineScheduler()
        self.session = SessionTracker(interval_min=BREAK_INTERVAL_MIN * self.personality.helpful_break_interval_factor())
        self.daily_announcer = DailyAnnouncer()
        self.uptime_watcher = LaptopUptimeWatcher()
        self.bus: EventBus | None = None
        self.on_quit: Callable[[], None] | None = None
        self.guard_mode = False
        self.focus_until: datetime | None = None
        self.level_meter = None
        self.conversation = ConversationContext(
            DATA_DIR / "conversation.jsonl",
            on_turn_dropped=lambda turn: self.episodic_memory.record("conversation", turn.text, importance=0.3),
        )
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
