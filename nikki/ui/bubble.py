"""Floating desktop pet and voice entry point.

Tap-to-talk remains the privacy-preserving default.  When
``NIKKI_WAKE_WORD`` is enabled, a cooperative background listener also accepts
"Hey Nikki" commands and feeds them through the exact same serialized command
and policy path as taps and typed requests.

The pet:
  - roams the screen on its own: mostly shuffles between the two bottom
    corners (hugging the left/right edges within a band near the screen
    bottom), with the occasional vertical patrol straight up one screen
    edge, a brief trail of your cursor along the bottom, and sometimes
    changes its mind partway through a walk and turns around -- draggable
    by hand at any time, which cancels the current walk and it settles
    wherever you drop it
  - has a face (blinking eyes, pupils that glance toward the cursor while
    idle) and a mood (happy/curious/sleepy/playful) that drifts every few
    minutes and colors its idle animation and what it says unprompted
  - occasionally says a short idle remark on its own, but ONLY ever when
    idle -- it never listens on its own; unprompted speech and the tap-to-talk
    mic-open are deliberately kept independent
  - an actual interaction is shown by the pet itself -- no generic
    recording/loading bubble: while listening it leans in with a soft
    breathing glow tinted by its mood and live sound waves (driven by
    nikki/perception/audio_level.py off actual mic input); while thinking it glows
    warm with a thought cloud and drifting sparkles, gently swaying as it
    mulls it over
  - has a matching system tray icon, and a right-click menu (also reachable
    on the tray icon) with Show/Hide, gesture-control toggle, face
    re-enrollment, and Quit -- so gesture control and face auth aren't
    voice-command-only
  - a click that isn't a drag queues one listen-then-respond job

Not implemented (this is a big feature area; see the conversation this
shipped in for the fuller EMO-style wishlist): window-avoidance/climbing on
app windows, following the literal cursor while wandering, hiding behind
windows, reacting to OS notifications, mini-games. What's here is a real
roaming character, not the full pet-simulation engine.

One persistent background thread (CommandWorker) processes every job -- taps,
typed commands, the periodic meeting check, and shutdown -- serialized through
a queue, in the order they arrive.

UI updates are marshalled back to the Qt main thread via a Qt signal, since
Qt widgets aren't safe to touch from a non-UI thread directly (a queued
signal/slot connection is).

Bubble (the pet widget) is composed out of several mixins, one per file, so
this module stays a manageable size:
  - ui_speech.py   (SpeechMixin)    -- idle quips/fidgets + the speech bubble
  - ui_wander.py   (WanderMixin)    -- roaming, cursor-relational play, sitting
  - ui_animation.py(AnimationMixin) -- sprite/fallback-face painting + anim state
  - ui_reactions.py(ReactionsMixin) -- the Phase 9 reaction dispatcher + bus handlers
  - ui_menu.py     (MenuMixin)      -- right-click/tray menu + forced poses
  - ui_drag.py     (DragMixin)      -- mouse press/move/release, falling
ui_shared.py holds the handful of constants/helpers more than one of those
needs (_COLORS, _make_dot_icon, sprite-size fallbacks).
"""
from __future__ import annotations

from typing import Callable

import inspect
import os
import queue
import random
import signal
import sys
import logging
import threading
import time
from datetime import datetime

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication, QWidget

from nikki.ai import agenda, mood_weighting, threads
from nikki.core.lifecycle import State, lifecycle
from nikki.avatar import reactions, sprites
from nikki.companion import dev_watch, music_sense, notifications, reminders, session_watch, special_days, weather_watch
from nikki.core import debug_log
from nikki.interaction import audio_duck, face_auth, follow_up, speech_choices, stt, talk_hotkey, tts, voice_interrupt
from nikki.perception import proactive_vision
from nikki.perception import gestures, presence, vision_games, win32_windows, window_watch
from nikki.perception.audio_level import LevelMeter
from nikki.perception.cursor_play import CursorPlayDetector
from nikki.companion.battery import BatteryMonitor
from nikki.core.bus import EventBus
from nikki.automation.commands import handle, muted_reply
from nikki.core.config import AUTH_REQUIRED
from nikki.ai.context import DesktopContext, activity_insights_enabled
from nikki.mind import day_plan as day_plan_module
from nikki.mind import insights as insights_module
from nikki.mind import triggers as suggestions_module
from nikki.mind import situation as situation_module
from nikki.core.orchestrator import CompanionOrchestrator, ReminderScheduler
from nikki.companion.meetings import check_and_join_due, current_meeting
from nikki.core.state import NikkiState

from nikki.avatar.ui_animation import AnimationMixin
from nikki.ui.ui_agenda import AgendaMixin
from nikki.ui.ui_avatar_3d import Avatar3DMixin
from nikki.ui.ui_drag import DragMixin
from nikki.ui.ui_emotion import EmotionMixin
from nikki.ui.ui_hand_play import HandPlayMixin
from nikki.ui.ui_menu import MenuMixin
from nikki.ui.ui_reactions import ReactionsMixin
from nikki.ui.ui_shared import _ANIM_TICK_MS
from nikki.ui.ui_debug_hud import DebugHUD
from nikki.ui.ui_director import DirectorMixin
from nikki.ui.ui_coaching_overlay import CoachingOverlay
from nikki.ui.ui_gaze_calibration import GazeCalibrationOverlay
from nikki.ui import ui_setup, ui_step_aside
from nikki.ui.ui_interview_dashboard import InterviewPage
from nikki.ui.ui_chat_bar import QuickChatBar
from nikki.ui.ui_speech import SpeechBubble, SpeechMixin
from nikki.ui.ui_perch import PerchMixin
from nikki.ui.ui_wander import WanderMixin, _MOOD_CHANGE_MS

_REAUTH_INTERVAL_S = 600
_GREETING_QUIET_S = 90.0
_FOCUS_END_TTL_S = 600.0
_SPECIAL_DAY_TTL_S = 6 * 3600.0
_NOTHING_HEARD_LINES = {
    "silence": "I didn't hear anything.",
    "unclear": "Sorry, I didn't catch that.",
    "no_mic": "I can't find a working microphone.",
    "denied": "My microphone is switched off in my permissions. Turn it on in the Nikki Hub, Settings tab.",
    "blocked": "Windows is blocking my microphone. Open the Nikki Hub, Settings tab, and I'll show you the switch.",
}
_STILL_LOADING_LINE = "Give me a moment, I'm still loading my ears."
_CLARIFY_LINES = (
    "Sorry, I didn't quite catch that — could you say it again?",
    "I missed part of that — mind repeating it?",
    "That came through a little unclear — what was that?",
    "Didn't quite get that — could you try once more?",
)
_TAP_LISTEN_S = 8.0
_TAP_RETRY_S = 6.0
_STILL_LISTENING_LINE = "I'm listening."
_TAP_PHRASE_S = 15.0

_TOP_CHECK_MS = 2000


_TYPED_LOCK = threading.Lock()


def _safe_bool_setting(name: str, default: bool) -> bool:
    try:
        from nikki.core import settings as _settings

        if name in _settings.SETTINGS:
            return _settings.get_bool(name)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ui.bubble:155", _nikki_exc)
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _stop_everything_compat(control_mod, state, via: str) -> tuple[bool, str]:
    stop_fn = getattr(control_mod, "stop_everything", None)
    if not callable(stop_fn):
        return False, ""
    try:
        sig = inspect.signature(stop_fn)
        params = list(sig.parameters.values())
        if "state" in sig.parameters or len(params) >= 2:
            return stop_fn(state, via=via)
    except (TypeError, ValueError):
        pass
    try:
        return stop_fn(via=via)
    except TypeError:
        return stop_fn(state, via=via)


API_CHAT_WAIT_S = 90.0


class ChatTicket:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.failed = False
        self.muted = False
        self.done = threading.Event()
        self.abandoned = threading.Event()


def _unmute_for_user(state) -> None:
    """Tapping or typing is the user asking to talk, so it lifts a mute or
    focus timer -- except a meeting's mute, which holds until the meeting
    ends (ui_agenda) so she never speaks up on a call."""
    if getattr(state, "muted_by_meeting", False):
        return
    state.muted = False
    state.focus_until = None


def _background_step(stage, action, *args, **kwargs):
    comp_id = "reminder_" + stage
    try:
        start = State.RECOVERING if stage == "recovery" else State.BUSY
        with lifecycle.operation(comp_id, start):
            result = action(*args, **kwargs)
    except Exception as exc:
        logging.getLogger(__name__).exception("background_step_failed", extra={"stage": stage})
        try:
            from nikki.core import health_notifications

            health_notifications.record_step_failure(comp_id, exc)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ui.bubble:214", _nikki_exc)
        return None
    try:
        from nikki.core import health_notifications

        health_notifications.record_step_success(comp_id)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ui.bubble:221", _nikki_exc)
    return result


class CommandWorker:
    """Runs every spoken or typed command on one thread, in order. All of that
    work goes through submit()."""

    def __init__(self, bus: EventBus) -> None:
        self.bus = bus
        self._jobs: "queue.Queue[tuple]" = queue.Queue()
        self._accepting_chat = threading.Event()
        self.clause_stream_running = lambda: False
        self.state = NikkiState()
        self.state.bus = bus
        self.orchestrator = CompanionOrchestrator(self.state, bus, submit_tick=self.submit_tick)
        self.state.orchestrator = self.orchestrator
        self.conversation_mode = follow_up.enabled_by_default()
        self._in_conversation = False
        self._question_pending = False
        self._barge_in_pending = False
        self._listening = False
        self._wake_idle = threading.Event()
        self._wake_idle.set()
        self.wake_monitor = stt.WakeWordMonitor(
            self._on_wake_phrase,
            can_listen=self._can_listen_for_wake_word,
        )
        tts.add_said_listener(self.state.record_spoken)
        self.state.gestures.attach_bus(bus)
        self.state.hand_play.attach_bus(bus)
        self.state.needs.subscribe_to(bus)
        self.state.recent_events.subscribe_to(bus)
        self._wire_emotion()
        self.state.daily_life.subscribe_to(bus)
        self.state.relationship_memory.subscribe_to(bus)
        self.state.episodic_memory.subscribe_to(bus)
        self.state.journal.subscribe_to(bus)
        self.state.suggestions.subscribe_to(bus)
        self.state.threads.attach_bus(bus)
        self.state.agenda.attach_bus(bus)
        self.state.notes.attach_bus(bus)
        self.state.accessibility.attach_bus(bus)
        self.state.availability.subscribe_to(bus)
        self.state.memory.subscribe_to(bus)
        self.state.routine.subscribe_to(bus)
        self.state.session.subscribe_to(bus, availability=self.state.availability)
        self.state.daily_announcer.subscribe_to(bus)
        self.state.uptime_watcher.subscribe_to(bus)
        self.state.on_quit = lambda: bus.publish("quit_requested")
        bus.subscribe("head_answer", lambda answer, **_: self.submit_command(answer))
        bus.subscribe("thread_opened", self._on_thread_opened)
        bus.subscribe("question_asked", self._on_question_asked)
        self.level_meter = LevelMeter()
        self.state.level_meter = self.level_meter
        self._battery = BatteryMonitor()
        self.music = music_sense.MusicMonitor()
        self.notifications = notifications.NotificationMonitor()
        self.window_watch = window_watch.WindowMoveWatcher(bus)
        self.session_watch = session_watch.SessionWatcher(bus)
        self.dev_watch = dev_watch.DevWatcher(bus)
        self.weather_watch = weather_watch.WeatherWatcher(bus)
        self.proactive_vision = proactive_vision.ProactiveVisionMonitor(bus)
        self.context = DesktopContext(
            bus, music=self.music, notifications=self.notifications, battery=self._battery
        )
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._last_auth_time = time.monotonic()
        self._away_since_auth = False
        bus.subscribe("idle_state", self._on_auth_idle)
        bus.subscribe("session_locked", self._on_auth_lock)
        bus.subscribe("session_woke", lambda **_: setattr(self, "_away_since_auth", True))
        self._last_exchange_at = float("-inf")
        self._light_tick_lock = threading.Lock()
        self._reminder_scheduler = ReminderScheduler(self._reminder_tick)
        self._ui_ready_event = threading.Event()

    def notify_ui_ready(self) -> None:
        if hasattr(self, "_ui_ready_event"):
            self._ui_ready_event.set()

    def _wait_for_ui_ready(self, timeout: float = 3.0) -> None:
        event = getattr(self, "_ui_ready_event", None)
        if event is not None:
            event.wait(timeout)

    def start(self) -> None:
        self._thread.start()

    def submit_tap(self) -> None:
        wake_idle = getattr(self, "_wake_idle", None)
        if wake_idle is not None:
            wake_idle.clear()
        wake_monitor = getattr(self, "wake_monitor", None)
        if wake_monitor is not None:
            wake_monitor.interrupt()
        self._jobs.put(("tap",))

    def submit_typed(self, phrase: str) -> None:
        """The chat bar: what they typed cuts in now. Her speech stops, an
        open mic closes (stt.cancel_listen), no follow-up mic opens in the
        meantime (_typed_pending), and the typed line runs next. Typed and
        spoken turns share one conversation history, so switching between
        them mid-conversation loses nothing."""
        if not isinstance(phrase, str) or not phrase.strip():
            return
        _unmute_for_user(self.state)
        self._last_input_mode = "typed"
        self._queue_typed(phrase)

    def chat_turn(self, phrase: str, timeout: float = API_CHAT_WAIT_S) -> dict:
        if not self._accepting_chat.is_set():
            raise ConnectionError("the conversation worker isn't running")
        ticket = ChatTicket()
        self._queue_typed(phrase, ticket)
        deadline = time.monotonic() + timeout
        while not ticket.done.wait(min(0.5, max(0.0, deadline - time.monotonic()))):
            if not self._accepting_chat.is_set():
                ticket.abandoned.set()
                raise ConnectionError("the conversation worker stopped")
            if time.monotonic() >= deadline:
                ticket.abandoned.set()
                raise TimeoutError("no reply in time")
        if ticket.failed and not ticket.lines:
            raise ConnectionError("that turn failed")
        return {"reply": " ".join(ticket.lines), "muted": ticket.muted}

    def _queue_typed(self, phrase: str, *ticket: ChatTicket) -> None:
        with _TYPED_LOCK:
            self._typed_waiting = getattr(self, "_typed_waiting", 0) + 1
        if tts.is_speaking() or tts.is_busy():
            tts.stop_speaking(source="typed")
        stt.cancel_listen()
        wake_idle = getattr(self, "_wake_idle", None)
        if wake_idle is not None:
            wake_idle.clear()
        wake_monitor = getattr(self, "wake_monitor", None)
        if wake_monitor is not None:
            wake_monitor.interrupt()
        self._jobs.put(("command", phrase, "typed", *ticket))

    def _typed_pending(self) -> bool:
        """A typed line is waiting: don't open the mic in front of it."""
        return getattr(self, "_typed_waiting", 0) > 0

    def submit_command(self, phrase: str) -> None:
        """Menu-triggered command (e.g. the Games submenu) -- runs `phrase`
        through the exact same handle() path a tapped voice command does,
        just skipping the initial mic listen that would normally produce
        it. Any follow-up listening the command itself does (a game asking
        for your next move) goes through the real mic, same as always."""
        wake_idle = getattr(self, "_wake_idle", None)
        if wake_idle is not None:
            wake_idle.clear()
        wake_monitor = getattr(self, "wake_monitor", None)
        if wake_monitor is not None:
            wake_monitor.interrupt()
        self._jobs.put(("command", phrase))

    def _can_listen_for_wake_word(self) -> bool:
        return bool(
            self._wake_idle.is_set()
            and not self._typed_pending()
            and not self._listening
            and not self._in_conversation
            and not tts.is_busy()
            and not tts.is_speaking()
            and not getattr(self, "clause_stream_running", lambda: False)()
        )

    def _on_wake_phrase(self, phrase: str) -> None:
        """Route ambient wake speech through the normal serialized worker."""
        if follow_up.is_stop_interrupt(phrase):
            return
        self._wake_idle.clear()
        command = follow_up.strip_wake_word(phrase)
        if command:
            self._jobs.put(("command", command))
        else:
            self._jobs.put(("tap",))

    def submit_tick(self) -> None:
        """The 60 s timer. The meeting check queues like any job, but everything
        else runs now on its own thread: while a conversation, game or
        interview holds the worker, reminders and housekeeping must not wait."""
        self._jobs.put(("tick",))
        if not self._light_tick_lock.acquire(blocking=False):
            return

        def run() -> None:
            try:
                with lifecycle.operation("housekeeping"):
                    self._lightweight_tick()
            except Exception as exc:
                logging.getLogger(__name__).exception("housekeeping_failed")
                print(f"Nikki: background tick failed ({type(exc).__name__}: {exc})", flush=True)
            finally:
                self._light_tick_lock.release()

        threading.Thread(target=run, name="nikki-tick", daemon=True).start()

    def submit_quit(self) -> None:
        lifecycle.set("application", State.STOPPING)
        self._jobs.put(("quit",))
        self._thread.join(timeout=10)

    def _run(self) -> None:
        lifecycle.set("worker", State.INITIALIZING)
        try:
            self._worker_loop()
        except BaseException as exc:
            lifecycle.set("worker", State.FAILED, error=exc)
            raise
        lifecycle.set("worker", State.STOPPED)

    def _worker_loop(self) -> None:
        for name in ("music", "notifications", "context", "window_watch", "session_watch",
                     "dev_watch", "weather_watch", "proactive_vision"):
            with lifecycle.operation(name, State.INITIALIZING, State.RUNNING):
                getattr(self, name).start()
        audio_duck.restore_leftovers()
        stt.calibrate()

        if AUTH_REQUIRED:
            self.bus.publish("state_changed", status="thinking")
            self.orchestrator.perform(
                "Let me see who's there.",
                "curious",
                reason="I said that because face authentication needed to check who was there.",
                source="auth",
            )
            name = face_auth.identify_or_passphrase(stt.listen)
            if not name:
                self.orchestrator.perform(
                    "I couldn't recognize you, and no passphrase matched. Shutting down.",
                    "sad",
                    reason="I said that because face verification could not confirm who was there.",
                    source="auth",
                )
                self.bus.publish("quit_requested")
                return
            self._last_auth_time = time.monotonic()
            self._away_since_auth = False
            self.orchestrator.perform(
                f"Hello, {name}! Good to see you.",
                "happy",
                reason=f"I greeted you because face recognition verified {name}.",
                source="auth",
            )
            self.bus.publish("state_changed", status="idle")
        else:
            self._wait_for_ui_ready()
            if follow_up.wake_word_enabled():
                self.orchestrator.perform("Hi! I'm here -- say Hey Nikki whenever you need me.", "happy")
            else:
                self.orchestrator.perform("Hi! I'm here -- tap me whenever you want to talk.", "happy")

        self._recover_reminders_on_startup()
        self._recover_work_on_startup()
        self._reminder_scheduler.start()
        try:
            self.wake_monitor.start()
            lifecycle.set("worker", State.RUNNING)
            self._accepting_chat.set()
            while True:
                kind, *rest = self._jobs.get()
                if kind == "quit":
                    break
                self._run_job(kind, rest)
        finally:
            self._accepting_chat.clear()
            lifecycle.set("worker", State.STOPPING)
            self._reminder_scheduler.stop()

        self.wake_monitor.stop()
        self.state.gestures.stop()
        self.state.hand_play.stop()
        for name in ("music", "notifications", "context", "window_watch", "session_watch",
                     "dev_watch", "weather_watch", "proactive_vision"):
            with lifecycle.operation(name, State.STOPPING, State.STOPPED):
                getattr(self, name).stop()
        self.orchestrator.close()
        tts.remove_said_listener(self.state.record_spoken)
        tts.remove_interrupt_listener(self._on_interrupted)

    def _wire_emotion(self) -> None:
        """The worker's half of the emotion pipeline: rule events into the
        engine, every engine update out as "emotion_update", and the user
        cutting Nikki off out as "user_interrupted"."""
        self.state.emotion.subscribe_to(self.bus)
        self.state.emotion.add_listener(self._on_emotion_changed)
        tts.add_interrupt_listener(self._on_interrupted)

    def _on_interrupted(self, source: str) -> None:
        """tts interrupt listener (audio or UI thread): the user cut Nikki
        off. The tap path already queues its own listen (ui_drag.py's
        _on_tapped); talking over her has no tap behind it, so this queues
        the listen that hears what they're saying -- or flags _converse()
        to continue listening if already inside a conversation."""
        self.bus.publish("user_interrupted", source=source)
        if source == "voice":
            if getattr(self, "_in_conversation", False):
                self._barge_in_pending = True
            else:
                self.submit_tap()

    def _on_emotion_changed(self, old, new) -> None:
        """Emotion engine listener, on whichever thread caused the update:
        every one goes out on the bus, so the avatar (Qt thread) follows
        the one source of truth."""
        self.bus.publish(
            "emotion_update", old=old.mood, new=new.mood, cause=new.cause, reason=new.reason,
            intensity=new.peak if new.reacting else new.intensity, settling=new.settling,
            acknowledged=new.acknowledged,
        )

    def _run_job(self, kind: str, rest: list) -> None:
        tts.clear_interrupt()
        trace = self.orchestrator.trace
        trace.begin(kind)
        try:
            if kind == "tap":
                self._listen_and_respond()
            elif kind == "tick":
                self._meeting_tick()
            elif kind == "command":
                is_typed = rest[1:2] == ["typed"]
                ticket = rest[2] if len(rest) > 2 else None
                if is_typed:
                    with _TYPED_LOCK:
                        self._typed_waiting = max(0, getattr(self, "_typed_waiting", 0) - 1)
                if ticket is not None and ticket.abandoned.is_set():
                    return
                self._current_command_typed = is_typed
                try:
                    if ticket is None:
                        self._run_command(rest[0])
                    elif self.state.muted and (reminder := muted_reply(rest[0])):
                        ticket.lines.append(reminder)
                    else:
                        from nikki.agent import approvals

                        with tts.capture_lines(ticket.lines), approvals.answers_from("api"):
                            self._run_command(rest[0])
                except Exception:
                    if ticket is not None:
                        ticket.failed = True
                    raise
                finally:
                    self._current_command_typed = False
                    if ticket is not None:
                        ticket.muted = bool(self.state.muted)
                        ticket.done.set()
            elif kind == "answer":
                self._listen_for_answer()
            elif kind == "answer_question":
                self._listen_for_question(*rest)
        except Exception as exc:
            trace.failed(exc)
            print(f"Nikki: that one didn't work ({type(exc).__name__}: {exc})", flush=True)
            bus = getattr(self, "bus", None)
            if bus is not None:
                bus.publish("state_changed", status="idle")
        finally:
            trace.end()
            tts.clear_interrupt()
            wake_idle = getattr(self, "_wake_idle", None)
            if wake_idle is not None:
                wake_idle.set()

    def _track_meeting(self, joined: str | None) -> None:
        """M2: keeps state.meeting on the scheduled meeting in progress, so
        Nikki stays quiet through it, and publishes meeting_ended once its
        window closes (quiet mode off, a check-in -- see ui_agenda.py).
        meeting_started (the reaction table's quiet mode) still fires only
        for a meeting Nikki just joined."""
        previous = self.state.meeting
        self.state.meeting = current_meeting() or joined
        if joined:
            self.bus.publish("meeting_started", text=joined)
        if previous and not self.state.meeting:
            self.bus.publish("meeting_ended", text=previous)

    def _should_greet(self, now: float | None = None) -> bool:
        """No greeting while Nikki is waiting on an answer -- this tap *is*
        the answer -- or within _GREETING_QUIET_S of the last exchange."""
        if self.state.threads.active() is not None:
            return False
        now = time.monotonic() if now is None else now
        return now - self._last_exchange_at >= _GREETING_QUIET_S

    def _needs_reauth(self) -> bool:
        """Re-check identity only when someone else could be at the desk:
        you went idle since the last check and it's been a while. A Windows
        unlock already proved who you are (see _on_auth_lock)."""
        if not AUTH_REQUIRED:
            return False
        if not getattr(self, "_away_since_auth", True):
            return False
        return (time.monotonic() - self._last_auth_time) > _REAUTH_INTERVAL_S

    def _on_auth_idle(self, idle: bool = False, **_ignored) -> None:
        if idle:
            self._away_since_auth = True

    def _on_auth_lock(self, locked: bool = False, **_ignored) -> None:
        """Locking means you left; unlocking means Windows just signed you
        back in, a stronger check than the camera match, so it counts as a
        fresh verification."""
        if locked:
            self._away_since_auth = True
        else:
            self._away_since_auth = False
            self._last_auth_time = time.monotonic()
            face_auth.mark_verified(None, "windows")

    def _reverify(self) -> bool:
        """Runs a fresh face check (with the usual passphrase fallback)
        before honoring a tap, if it's been long enough since the last one
        that we shouldn't just assume it's still the same person sitting
        there. Returns whether it's OK to proceed."""
        self.bus.publish("state_changed", status="thinking")
        name = face_auth.identify_or_passphrase(stt.listen)
        if not name:
            self.orchestrator.trace.expect_reason("I don't recognize you, so I can't help with that right now.", "I said that because face verification could not confirm who was there.", "auth")
            self.orchestrator.say("I don't recognize you, so I can't help with that right now.")
            return False
        self._last_auth_time = time.monotonic()
        self._away_since_auth = False
        self.orchestrator.trace.expect_reason(f"Welcome back, {name}.", f"I welcomed you back because face recognition verified {name}.", "auth")
        self.orchestrator.perform(f"Welcome back, {name}.", "happy")
        return True

    def _listen_and_respond(self) -> None:
        _unmute_for_user(self.state)
        if not stt.ready():
            self.orchestrator.trace.expect_reason(_STILL_LOADING_LINE, "I said that because you tapped me while the speech model was still loading.", "tap")
            self.orchestrator.say(_STILL_LOADING_LINE)
            self.bus.publish("state_changed", status="idle")
            return
        reverified = False
        if self._needs_reauth():
            try:
                if not self._reverify():
                    self.bus.publish("state_changed", status="idle")
                    return
                reverified = True
            except Exception:
                self.bus.publish("state_changed", status="idle")
                raise

        if not reverified and self._should_greet():
            if self.state.affection.nickname():
                self.state.relationship_memory.mark("first_nickname")
            self.bus.publish("greeted")

        self._in_conversation = True
        self._barge_in_pending = False
        try:
            if self._typed_pending():
                return
            spoken = self._listen_once(timeout=_TAP_LISTEN_S)
            if not spoken and stt.last_status == "silence":
                self.orchestrator.trace.expect_reason(_STILL_LISTENING_LINE, "I said that because you tapped me but hadn't started talking yet.", "tap")
                self.orchestrator.say(_STILL_LISTENING_LINE)
                spoken = self._listen_once(timeout=_TAP_RETRY_S)
                if not spoken and stt.last_status == "silence":
                    return
            clarified = False
            if self._needs_clarification(spoken) and not self.state.muted and not self._typed_pending():
                clarified = True
                spoken = self._clarify_and_retry(timeout=_TAP_RETRY_S)
            self.bus.publish("state_changed", status="thinking")
            if not spoken:
                if clarified and stt.last_status == "silence":
                    return
                if (line := _NOTHING_HEARD_LINES.get(stt.last_status)) is not None:
                    self.orchestrator.trace.expect_reason(line, "I said that because you tapped me to talk and I didn't catch clear speech.", "tap")
                    self.orchestrator.say(line)
                return
            self._converse(spoken)
        finally:
            self._in_conversation = False
            self._barge_in_pending = False
            self.bus.publish("state_changed", status="idle")

    def _clarification_line(self) -> str:
        history = getattr(self.state, "dialogue_history", None)
        if history is not None and hasattr(history, "pick_fresh"):
            return history.pick_fresh(_CLARIFY_LINES)
        return random.choice(_CLARIFY_LINES)

    def _needs_clarification(self, spoken: str | None) -> bool:
        if getattr(self, "_speech_question", ""):
            return True
        status = getattr(stt, "last_status", None)
        confidence = getattr(stt, "last_confidence", None)
        if not spoken:
            return status == "unclear"
        return confidence == "low"

    def _clarify_and_retry(self, timeout: float) -> str | None:
        line = getattr(self, "_speech_question", "") or self._clarification_line()
        self._suppress_question_for(line)
        self.orchestrator.trace.expect_reason(
            line,
            "I asked you to repeat that because the audio came through unclear.",
            "tap",
        )
        self.bus.publish("state_changed", status="speaking")
        self.orchestrator.say(line)
        if self.state.muted or self._typed_pending():
            return None
        spoken = self._listen_once(timeout=timeout)
        if getattr(self, "_speech_question", ""):
            self.orchestrator.say("I'm still unsure. You can type the request instead.")
            return None
        return spoken

    def _suppress_question_for(self, text: str) -> None:
        key = " ".join((text or "").split()).lower()
        if not key:
            return
        suppressed = getattr(self, "_suppress_question_texts", None)
        if suppressed is None:
            suppressed = []
            self._suppress_question_texts = suppressed
        suppressed.append(key)
        if len(suppressed) > 8:
            del suppressed[:-8]

    def _converse(self, spoken: str) -> None:
        """Answer, then keep the conversation going (follow_up.py): the mic
        stays open for the next sentence -- especially whenever she asks a question
        or the user barged in with their voice -- so one tap carries a natural
        back-and-forth. Silence ends it quietly."""
        self._question_pending = False
        self._barge_in_pending = False
        self._respond(spoken)
        turns = 0
        while True:
            barge_in = getattr(self, "_barge_in_pending", False)
            is_question = getattr(self, "_question_pending", False)
            if not barge_in:
                if turns >= follow_up.MAX_FOLLOW_UPS:
                    return
                if not is_question and (not getattr(self, "conversation_mode", False) or follow_up.ends_conversation(spoken)):
                    return
            if self.state.muted or self._typed_pending():
                self._barge_in_pending = False
                return
            wait_s = follow_up.QUESTION_ANSWER_WAIT_S if is_question else follow_up.FOLLOW_UP_WAIT_S
            self._question_pending = False
            self._barge_in_pending = False
            turns += 1
            spoken = self._listen_once(timeout=wait_s)
            if self._needs_clarification(spoken) and not self.state.muted and not self._typed_pending():
                spoken = self._clarify_and_retry(timeout=wait_s)
            self.bus.publish("state_changed", status="thinking")
            if not spoken:
                return
            if speech_choices.is_closer(spoken, self.state):
                self.orchestrator.trace.expect_reason("Okay.", "I said okay because you wrapped up the conversation.", "tap")
                self.orchestrator.say("Okay.")
                return
            self._respond(spoken)

    def _on_thread_opened(self, **_payload) -> None:
        """Bus listener (any thread): she just asked you something. Inside a
        conversation the follow-up listen already covers the answer;
        otherwise -- a reminder check-in, a break offer -- queue a listen
        for it, so answering needs no tap."""
        if not self.state.muted and getattr(self, "conversation_mode", False) and not getattr(self, "_in_conversation", False):
            self._jobs.put(("answer",))

    def _on_question_asked(self, text: str = "", **_payload) -> None:
        """Bus listener (question_asked): Nikki asked the user a question.
        She must listen for their spoken answer once playback finishes, hands-free."""
        if self.state.muted or self._typed_pending():
            return
        if bool(getattr(self.state, "meeting", None)):
            return
        focus_mode = getattr(getattr(self, "context", None), "focus_mode", None) or getattr(self.state, "focus_mode", None)
        if focus_mode in ("fullscreen", "video"):
            return
        availability = getattr(self.state, "availability", None)
        if availability is not None and getattr(availability, "away", False):
            return
        if getattr(self, "_current_command_typed", False):
            return
        suppressed = getattr(self, "_suppress_question_texts", None)
        key = " ".join((text or "").split()).lower()
        if suppressed and key in suppressed:
            suppressed.remove(key)
            return
        in_conv = getattr(self, "_in_conversation", False)
        if not in_conv and not getattr(self, "conversation_mode", False):
            return
        self._question_pending = True
        if not in_conv and not getattr(self, "_listening", False):
            self._jobs.put(("answer_question", text))

    def _listen_for_question(self, asked_text: str = "") -> None:
        """Hands-free listening job triggered whenever Nikki asks the user any question.
        Waits until her question finishes playing, then opens the microphone
        for their answer."""
        if self.state.muted or self._typed_pending() or self._needs_reauth():
            self._question_pending = False
            return
        self._in_conversation = True
        listened = False
        self._question_pending = False
        self._barge_in_pending = False
        try:
            finished_at = getattr(tts, "last_finished_at", None)
            said_at = getattr(tts, "last_said_at", None) or 0.0
            self._already_spoken_hint = bool(
                not (tts.is_busy() or tts.is_speaking())
                and isinstance(finished_at, (int, float))
                and isinstance(said_at, (int, float))
                and finished_at >= said_at > 0
            )
            if not self._wait_until_question_asked():
                return
            if self._typed_pending():
                return
            listened = True
            self.bus.publish("state_changed", status="listening")
            spoken = self._listen_once(timeout=follow_up.QUESTION_ANSWER_WAIT_S)
            if self._needs_clarification(spoken) and not self.state.muted and not self._typed_pending():
                spoken = self._clarify_and_retry(timeout=follow_up.QUESTION_ANSWER_WAIT_S)
            self.bus.publish("state_changed", status="thinking")
            if not spoken:
                return
            if speech_choices.is_closer(spoken, self.state):
                self.orchestrator.say("Okay.")
                return
            self._converse(spoken)
        finally:
            self._in_conversation = False
            self._barge_in_pending = False
            if listened:
                self.bus.publish("state_changed", status="idle")

    def _listen_for_answer(self) -> None:
        """The "answer" job: once she has finished asking, listen for the
        reply. Silence closes it quietly -- the question stays open for a
        later tap until it expires. Never for an unverified user (face
        gate), and not if the question was already answered."""
        if (self.state.muted or self._in_conversation or self._needs_reauth()):
            return
        self._in_conversation = True
        self._barge_in_pending = False
        listened = False
        try:
            if not self._wait_until_question_asked():
                return
            store = getattr(self.state, "threads", None)
            if store is None or store.active() is None:
                return
            if self._typed_pending():
                return
            listened = True
            spoken = self._listen_once(timeout=follow_up.FOLLOW_UP_WAIT_S)
            if self._needs_clarification(spoken) and not self.state.muted and not self._typed_pending():
                spoken = self._clarify_and_retry(timeout=follow_up.FOLLOW_UP_WAIT_S)
            self.bus.publish("state_changed", status="thinking")
            if not spoken:
                return
            if speech_choices.is_closer(spoken, self.state):
                self.orchestrator.trace.expect_reason("Okay.", "I said okay because you wrapped up the conversation.", "tap")
                self.orchestrator.say("Okay.")
                return
            self._converse(spoken)
        finally:
            self._in_conversation = False
            self._barge_in_pending = False
            if listened:
                self.bus.publish("state_changed", status="idle")

    def _wait_until_question_asked(self, already_spoken: bool = False) -> bool:
        """Blocks until her question has been spoken, so the mic never
        hears her own voice. When `already_spoken` is True (e.g. after
        synchronous _respond()), skips the 1.5s start-wait poll so the mic
        opens immediately. False if speech never finishes within
        follow_up.QUESTION_SPEAK_MAX_S."""
        already_spoken = already_spoken or bool(getattr(self, "_already_spoken_hint", False))
        self._already_spoken_hint = False
        if not already_spoken:
            start_by = time.monotonic() + follow_up.QUESTION_START_WAIT_S
            while not (tts.is_busy() or tts.is_speaking()) and time.monotonic() < start_by:
                time.sleep(0.05)
        done_by = time.monotonic() + follow_up.QUESTION_SPEAK_MAX_S
        while tts.is_busy() or tts.is_speaking():
            if time.monotonic() >= done_by:
                return False
            time.sleep(0.1)
        pause = follow_up.AFTER_QUESTION_PAUSE_S
        finished_at = getattr(tts, "last_finished_at", None)
        if already_spoken and isinstance(finished_at, (int, float)):
            elapsed = max(0.0, time.monotonic() - finished_at)
            pause = max(0.0, pause - elapsed)
        if pause > 0:
            time.sleep(pause)
        return True

    def _listen_once(self, timeout: float) -> str | None:
        self._listening = True
        self._last_input_mode = "voice"
        self.bus.publish("state_changed", status="listening")
        if _safe_bool_setting("NIKKI_STREAM_CLAUSES", True):
            try:
                from nikki.agent import control as agent_control

                if hasattr(agent_control, "prewarm"):
                    agent_control.prewarm(self.state)
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("ui.bubble:938", _nikki_exc)
        self.level_meter.start()
        handoff = voice_interrupt.claim_handoff()
        self._speech_question = ""
        previous = stt.last_alternatives
        try:
            if handoff is not None:
                spoken = stt.listen(phrase_time_limit=_TAP_PHRASE_S, timeout=timeout, source=handoff)
            else:
                spoken = stt.listen(phrase_time_limit=_TAP_PHRASE_S, timeout=timeout)
        finally:
            self._listening = False
            self.level_meter.stop()
        # Only use a freshly published list that contains this exact transcript.
        # Failed listens, Whisper and other listeners can leave unrelated metadata.
        alternatives = stt.last_alternatives
        if (spoken and alternatives is not previous and any(item is spoken for item in alternatives)
                and not self.state.muted and not follow_up.is_stop_interrupt(spoken)):
            decision = speech_choices.choose(alternatives, speech_choices.Context.from_state(self.state),
                                             preferred=spoken)
            self._speech_question = decision.clarification
            spoken = decision.text or None
        self.orchestrator.trace.heard(spoken, "unclear" if self._speech_question else stt.last_status)
        return spoken

    def _respond(self, spoken: str) -> None:
        if getattr(self, "_current_command_typed", False):
            try:
                sig = inspect.signature(handle)
                accepts_source = "source" in sig.parameters or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
                )
            except (TypeError, ValueError):
                accepts_source = False
            if accepts_source:
                handle(spoken, None, self.state, source="typed")
            else:
                handle(spoken, None, self.state)
        else:
            handle(spoken, None, self.state)
        self._last_exchange_at = time.monotonic()
        self.state.affection.record("conversation")
        self.state.relationship_memory.note_conversation()

    def _run_command(self, phrase: str) -> None:
        """Menu-triggered command or typed chat input (see submit_command).
        Voice/menu responses that ask a question automatically open the mic;
        typed chat inputs keep control with the chat bar."""
        typed = getattr(self, "_current_command_typed", False)
        if self._needs_reauth():
            try:
                if not self._reverify():
                    self.bus.publish("state_changed", status="idle")
                    return
            except Exception:
                self.bus.publish("state_changed", status="idle")
                raise
        self.bus.publish("state_changed", status="thinking")
        self._in_conversation = True
        self._question_pending = False
        self._barge_in_pending = False
        try:
            self._respond(phrase)
            barge_in = getattr(self, "_barge_in_pending", False)
            ask_follow = not typed and getattr(self, "_question_pending", False)
            if (barge_in or ask_follow) and not self.state.muted and not self._typed_pending():
                self._question_pending = False
                self._barge_in_pending = False
                if barge_in:
                    ready = True
                else:
                    self._already_spoken_hint = True
                    ready = self._wait_until_question_asked()
                if ready and not self._typed_pending():
                    self.bus.publish("state_changed", status="listening")
                    wait_s = follow_up.FOLLOW_UP_WAIT_S if barge_in else follow_up.QUESTION_ANSWER_WAIT_S
                    spoken = self._listen_once(timeout=wait_s)
                    if self._needs_clarification(spoken) and not self.state.muted and not self._typed_pending():
                        spoken = self._clarify_and_retry(timeout=wait_s)
                    self.bus.publish("state_changed", status="thinking")
                    if spoken and not speech_choices.is_closer(spoken, self.state):
                        self._converse(spoken)
            else:
                self._question_pending = False
        finally:
            self._in_conversation = False
            self._barge_in_pending = False
            if not self._typed_pending():
                self.bus.publish("state_changed", status="idle")

    def _propose_weekly_review(self) -> None:
        """P6.7: once per ISO week, Sunday evening: what the week added up to,
        and one question about this week's goals."""
        from datetime import datetime as _dt

        now = _dt.now()
        if not insights_module.weekly_due(now):
            return
        state = self.state
        digests = getattr(state, "digests", None)
        notes = getattr(state, "notes", None)
        goals = getattr(state, "goals", None)
        agenda = getattr(state, "agenda", None)
        journal = getattr(state, "journal", None)
        if (digests is None and journal is None) or notes is None or goals is None or agenda is None:
            return
        summary = insights_module.weekly(digests, notes, goals, now, getattr(state, "learning", None), journal=journal)
        text = insights_module.describe_weekly(summary)
        question = None
        week_goals = [t for t, h, _p in summary["goals"] if h == "week"]
        if week_goals:
            prompt = "Do you want to keep, change or drop this week's goals?"
            text += f" {prompt}"
            question = (
                threads.AI_QUESTION,
                {
                    "source": "weekly_review",
                    "question": prompt,
                    "goals": week_goals,
                },
            )
        agenda.propose("weekly_review", text, 0.6, 6 * 3600.0, thread=question)
        insights_module.mark_weekly(now)

    def _propose_missed_reminders(self, missed_items: list[dict]) -> None:
        queued = {
            rid for proposal in self.state.agenda.pending() if proposal.source == "missed_reminders"
            for rid in proposal.data.get("reminder_ids", ())
        }
        valid = [m for m in missed_items if m.get("what") and m.get("id") and m["id"] not in queued]
        if not valid:
            return
        whats = [m["what"] for m in valid]
        missed_ids = [str(m["id"]) for m in valid]
        listed = ", ".join(whats[:3])
        more = f" and {len(whats) - 3} more" if len(whats) > 3 else ""
        ctx: dict = {"what": listed, "reminder_ids": missed_ids}
        if len(missed_ids) == 1:
            ctx["reminder_id"] = missed_ids[0]
        whats_by_id = {str(m["id"]): m["what"] for m in valid}
        self.state.agenda.propose(
            "missed_reminders",
            f"While I was away, you missed: {listed}{more}.",
            reminders.REMINDER_URGENCY,
            12 * 3600.0,
            thread=(threads.REMINDER_ACK, ctx),
            data={"reminder_ids": missed_ids, "whats_by_id": whats_by_id},
        )

    def _restore_reminder_ack(self, report, *, startup=False) -> None:
        state = self.state
        store = getattr(state, "threads", None)
        if store is None or not hasattr(store, "recover_ack"):
            return
        try:
            candidates = report.awaiting_ack + report.uncertain
            if startup:
                restored = store.restore(ack_ids={row["id"] for row in candidates})
                covered = set()
                for thread in restored:
                    if thread.kind == threads.REMINDER_ACK:
                        covered.update(thread.context.get("reminder_ids") or [])
                        covered.add(thread.context.get("reminder_id"))
                self._pending_reminder_review = {row["id"]: row for row in candidates if row["id"] not in covered}
            pending = getattr(self, "_pending_reminder_review", {})
            if not startup and candidates:
                pending.update((row["id"], row) for row in candidates)
                self._pending_reminder_review = pending
            if not pending or report.to_deliver or report.missed or store.active() is not None:
                return
            if (getattr(state, "muted", False) or getattr(state, "meeting", None)
                    or getattr(state, "muted_by_meeting", False)
                    or not getattr(getattr(state, "availability", None), "present", True)):
                return
            from nikki.ui import ui_toast

            while pending:
                rid = next(reversed(pending))
                recovered = store.recover_ack(pending[rid])
                pending.pop(rid)
                if recovered:
                    ui_toast.post(recovered.question, f"{recovered.context['what']} — say done or later.")
                    break
        except Exception as exc:
            debug_log.log("reminder", action="ack_restore_failed", error=type(exc).__name__)

    def _recover_reminders_on_startup(self) -> None:
        """Restore pending reminder questions, recover interrupted/overdue
        reminders, and preserve delivered reminders awaiting acknowledgement."""
        try:
            rem_store = getattr(self.state, "reminders", None)
            if rem_store is not None and hasattr(rem_store, "recover_on_startup"):
                with lifecycle.operation("startup_recovery", State.RECOVERING):
                    report = rem_store.recover_on_startup()
                _background_step("restore_ack", CommandWorker._restore_reminder_ack, self, report, startup=True)
                if report.missed:
                    _background_step("startup_missed", self._propose_missed_reminders, report.missed)
                for item in report.to_deliver:
                    _background_step("startup_agenda", reminders.propose, self.state, item["what"],
                                     reminder_id=item.get("id"))
        except Exception:
            logging.getLogger(__name__).exception("reminder_startup_recovery_failed")

    def _recover_work_on_startup(self) -> None:
        from nikki.mind import work_state

        store = work_state.store_for(self.state)
        if store is None:
            return
        try:
            from nikki.agent import task_runner

            live = task_runner.peek()
            active = str(getattr(live, "task_id", "") or "") if live is not None and getattr(live, "active", False) else ""
            with lifecycle.operation("work_state_recovery", State.RECOVERING):
                report = work_state.reconcile_startup(store, active_task_id=active)
                from nikki.agent import session_tracker

                session_tracker.shared().attach_store(store)
        except Exception:
            logging.getLogger(__name__).exception("work_state_startup_recovery_failed")
            return
        debug_log.log("work_state", action="startup_recovery", recovered=len(report.recovered),
                      unconfirmed=len(report.unconfirmed), approvals_voided=report.approvals_voided, errors=report.errors)
        waiting = report.recovered + report.unconfirmed
        if waiting:
            from nikki.ui import ui_toast

            ws = work_state.load(store, waiting[0])
            if ws is not None:
                more = f" and {len(waiting) - 1} more" if len(waiting) > 1 else ""
                ui_toast.post("Unfinished work", f"'{ws.title}'{more} stopped when I closed. Say 'where were we' to pick it up.")

    def _reminder_tick(self, *, maintenance=True):
        store = self.state.reminders
        if maintenance and hasattr(store, "recovery_tick"):
            report = _background_step("recovery", store.recovery_tick)
            if report and report.missed:
                _background_step("missed", self._propose_missed_reminders, report.missed)
            if report and (report.uncertain or getattr(self, "_pending_reminder_review", None)):
                _background_step("restore_ack", CommandWorker._restore_reminder_ack, self, report)
        if hasattr(store, "poll_due"):
            items = _background_step("due", store.poll_due, maintenance=maintenance) or []
        elif hasattr(store, "due_items"):
            items = _background_step("due", store.due_items) or []
        else:
            items = [{"what": what} for what in (_background_step("due", store.due) or [])]
        if (maintenance or items) and hasattr(store, "sweep_due"):
            retry, missed = _background_step("retry", store.sweep_due) or ([], [])
            if missed:
                ids = [str(m["id"]) for m in missed if m.get("id")]
                items = [item for item in items if item.get("id") not in ids]
                agenda_store = getattr(self.state, "agenda", None)
                if hasattr(agenda_store, "remove_reminders"):
                    _background_step("remove_stale", agenda_store.remove_reminders, ids)
                _background_step("missed", self._propose_missed_reminders, missed)
            items.extend(retry)
        for item in items:
            _background_step("reminder_agenda", reminders.propose, self.state, item["what"],
                             reminder_id=item.get("id"))

    def _lightweight_tick(self) -> None:
        """The part of the 60 s tick that joins no meeting, so it runs off the
        worker thread (see submit_tick). It must never speak directly: it can
        now fire mid-conversation, so lines go through the agenda, which
        waits for a lull."""
        if not hasattr(self, "_reminder_scheduler"):
            CommandWorker._reminder_tick(self)
        self.bus.publish("background_tick")
        before = self.state.affection.last_seen
        self.state.affection.decay_if_ignored()
        if self.state.affection.last_seen != before:
            self.bus.publish("ignored")
        if self.state.focus_until is not None and datetime.now() >= self.state.focus_until:
            self.state.muted = False
            self.state.focus_until = None
            self.state.agenda.propose("focus_end", "Focus time's up, I'm back!", agenda.IMPORTANT, _FOCUS_END_TTL_S)
        if special_days.greet_if_special(
            say=lambda line: self.state.agenda.propose("special_day", line, agenda.IMPORTANT, _SPECIAL_DAY_TTL_S)
        ):
            from datetime import date

            event = "birthday" if special_days.celebration_for(date.today()) == "birthday" else "holiday"
            self.state.affection.record(event)
        self.context.poll_battery()
        self.state.memory.analyze()
        self.state.semantic_memory.prune_stale()
        self.state.episodic_memory.prune_old()
        self.state.journal.prune_old()
        digests = getattr(self.state, "digests", None)
        if digests is not None:
            include_activity = activity_insights_enabled()
            try:
                sig = inspect.signature(digests.refresh)
                accepts_kw = "include_activity" in sig.parameters or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
                )
            except (TypeError, ValueError):
                accepts_kw = False
            if accepts_kw:
                digests.refresh(self.state.journal, include_activity=include_activity)
            else:
                digests.refresh(self.state.journal)
        if activity_insights_enabled():
            situation_module.refresh(self.state)
        for slipped in day_plan_module.rollover(self.state):
            self.state.agenda.propose(
                "task_strike", day_plan_module.strike_question(slipped), 0.5, 4 * 3600.0,
                thread=(threads.TASK_STRIKE, {"task": slipped.id}),
            )
        self._propose_weekly_review()
        suggestions_module.run_tick(self.state)
        self.state.routine.check()
        check_phase = getattr(self.state.routine, "check_phase", None)
        if check_phase is not None:
            check_phase()
        try:
            self.state.daily_announcer.check(agenda=self.state.agenda)
        except TypeError:
            self.state.daily_announcer.check()
        self.state.uptime_watcher.check()

    def _meeting_tick(self) -> None:
        self._track_meeting(check_and_join_due())


class Bubble(ui_step_aside.StepAsideMixin, DragMixin, WanderMixin, PerchMixin, AnimationMixin, SpeechMixin, ReactionsMixin, EmotionMixin, AgendaMixin, MenuMixin, HandPlayMixin, Avatar3DMixin, DirectorMixin, QWidget):
    talk_hotkey_pressed = Signal()
    quit_requested_signal = Signal()
    _ui_dispatch = Signal(object)

    def _invoke_ui_callback(self, fn) -> None:
        if callable(fn):
            fn()

    def _on_talk_hotkey(self) -> None:
        """Ctrl+Alt+N (or NIKKI_TALK_HOTKEY) from any app: exactly a tap --
        starts a listen, or cuts her off mid-sentence -- and brings her back
        into view if she was hidden, so you can see her listening."""
        if not self.isVisible():
            self.show()
        self.bring_to_top()
        self._on_tapped()

    def bring_to_top(self) -> None:
        """Back to the top of the always-on-top band -- without taking the
        keyboard focus, so a hotkey press never pulls you out of your app.
        Not while a dialog of hers is open (ui_step_aside.py)."""
        if getattr(self, "_aside_for", None) is not None:
            return
        if sys.platform == "win32":
            win32_windows.raise_topmost(int(self.winId()))
            if self._avatar_3d is not None and self._avatar_3d.isVisible():
                win32_windows.raise_topmost(int(self._avatar_3d.winId()))
        else:
            self.raise_()
            if self._avatar_3d is not None and self._avatar_3d.isVisible():
                self._avatar_3d.raise_()

    def _keep_on_top(self) -> None:
        """_TOP_CHECK_MS timer: another program's always-on-top window (a
        video's picture-in-picture, Task Manager) covering her puts her
        back on top. Never over a fullscreen game or video, never when
        nothing covers her (her own bubble and chat bar stay above her)."""
        if not self.isVisible() or getattr(self, "_focus_mode", "normal") == "fullscreen" or sys.platform != "win32":
            return
        if getattr(self, "_aside_for", None) is not None:
            return
        hwnd = int(self.winId())
        if not win32_windows.covered_by_other_program(hwnd):
            return
        win32_windows.raise_topmost(hwnd)
        if self._avatar_3d is not None and self._avatar_3d.isVisible():
            win32_windows.raise_topmost(int(self._avatar_3d.winId()))
        for widget in QApplication.topLevelWidgets():
            if widget is not self and widget.isVisible() and widget.windowFlags() & Qt.WindowStaysOnTopHint:
                widget.raise_()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if sys.platform == "win32":
            win32_windows.raise_topmost(int(self.winId()))
        self.bring_to_top()
        if self._avatar_3d is not None and getattr(self._avatar_3d, "scene_ready", True):
            self._avatar_3d.sync_to_companion()
            self._avatar_3d.show()
            if not getattr(self._avatar_3d, "_ready_signaled", False):
                self._on_avatar_3d_ready()
        if hasattr(self.worker, "notify_ui_ready"):
            self.worker.notify_ui_ready()

    def _on_avatar_3d_ready(self) -> None:
        """Called as soon as the 3D viewport finishes loading and is ready to render."""
        if self._avatar_3d is not None and self.isVisible():
            self._avatar_3d.sync_to_companion()
            self._avatar_3d.show()
            self.bring_to_top()
            self.update()
        if hasattr(self.worker, "notify_ui_ready"):
            self.worker.notify_ui_ready()

    def _on_avatar_3d_error(self, message: str = "") -> None:
        """Fall back cleanly to the 2D sprites if asynchronous 3D loading fails or times out."""
        debug_log.log(f"3D avatar failed to load asynchronously ({message}); using the 2D sprites")
        print(f"Nikki: 3D avatar unavailable ({message}); using 2D sprites", flush=True)
        self._hide_avatar_3d()
        appearance = self.worker.state.appearance
        sprites.set_skin(appearance.skin_name)
        self._resize_keeping_feet(appearance.size_scale)
        self.update()
        if hasattr(self.worker, "notify_ui_ready"):
            self.worker.notify_ui_ready()

    @property
    def mood(self) -> str:
        """What Nikki feels right now, read from the emotion engine -- the
        one source of truth the pose, glow, walk speed, face and voice all
        follow. A Bubble built without an engine (tests) keeps a plain
        value."""
        engine = self._emotion_engine()
        if engine is not None and engine.mood:
            return engine.mood
        return self.__dict__.get("_mood_fallback", "content")

    @mood.setter
    def mood(self, value: str) -> None:
        engine = self._emotion_engine()
        if engine is not None:
            engine.set_baseline(value, reason="direct")
        else:
            self.__dict__["_mood_fallback"] = value

    def __init__(self, worker: CommandWorker) -> None:
        super().__init__()
        self.worker = worker
        self.status = "idle"
        self._personality = worker.state.personality
        self._set_baseline_mood(
            mood_weighting.wake_mood(
                datetime.now().hour,
                self.worker.state.needs,
                self.worker.state.recent_events.active(),
                extra_bias=self.worker.state.emotional_events.bias_weights(),
            ),
            "startup",
        )
        self._last_gesture_at: dict[str, float] = {}
        self._idle_since = 0.0
        self._last_check_at = 0.0
        self._unanswered_checks = 0
        self._cursor_play = CursorPlayDetector()
        self._napped_at_press = False
        self._voice_live = False
        self._mouth_open = False
        self._mouth_level = 0.0
        self._phase = 0.0
        self._ui_dispatch.connect(self._invoke_ui_callback, Qt.QueuedConnection)
        self._ui_dispatch_ready = True
        self.quit_requested_signal.connect(self._quit_with_farewell, Qt.QueuedConnection)
        worker.bus.subscribe("state_changed", self._apply_status)
        worker.bus.subscribe("user_said", lambda text="": self._show_user_speech(text))
        worker.bus.subscribe("background_tick", self._refresh_tray_tooltip)
        worker.bus.subscribe("background_tick", self._on_daily_life_tick)
        worker.bus.subscribe("app_focused", self._on_app_focused)
        worker.bus.subscribe("companion_request", self._on_companion_request)
        worker.bus.subscribe("habit_detected", self._on_habit_detected)
        worker.bus.subscribe("milestone_reached", self._on_milestone_reached)
        worker.bus.subscribe("routine_transition", self._on_routine_transition)
        worker.bus.subscribe("routine_phase_changed", self._on_routine_phase_changed)
        worker.bus.subscribe("break_suggested", self._on_break_suggested)
        worker.bus.subscribe("proactive_vision_insight", self._on_vision_insight)
        worker.bus.subscribe("morning_briefing_due", self._on_morning_briefing_due)
        worker.bus.subscribe("evening_recap_due", self._on_evening_recap_due)
        worker.bus.subscribe("hide_and_seek_start", self._on_hide_and_seek_start)
        worker.bus.subscribe("hide_and_seek_end", self._on_hide_and_seek_end)
        worker.bus.subscribe("guard_alert", self._on_guard_alert)
        worker.bus.subscribe("greeted", self._on_greeted)
        worker.bus.subscribe("praise", self._on_praise)
        worker.bus.subscribe("chase_caught", self._on_chase_caught)
        worker.bus.subscribe("teased", self._on_teased)
        worker.bus.subscribe("long_session", self._on_long_session)
        worker.bus.subscribe("session_locked", self._on_session_locked)
        worker.bus.subscribe("session_woke", self._on_session_woke)
        worker.bus.subscribe("idle_state", self._on_idle_state)
        worker.bus.subscribe("weather_state", self._on_weather_state)
        worker.bus.subscribe("llm_emotion", self._on_llm_emotion)
        self._wire_emotion(worker.bus)
        for _event in reactions.REACTIONS:
            worker.bus.subscribe(_event, lambda _e=_event, **payload: self._dispatch_reaction(_e, **payload))
        self._drag_offset: QPoint | None = None
        self._press_pos: QPoint | None = None
        self._falling = False
        self._fall_vel = 0.0
        self._fall_target_y = 0
        self._pet_timer = QTimer(self)
        self._pet_timer.setSingleShot(True)
        self._pet_timer.timeout.connect(self._on_pet_hold)
        self._petted_this_press = False

        self._facing = 1
        self._wander_target: QPoint | None = None
        self._is_wandering = False
        self._patrol_facing: int | None = None
        self._turning = False
        self._walk_origin: QPoint | None = None
        self._reversed = False
        self._reverse_roll: float | None = None
        self._following = False
        self._follow_until = 0.0
        self._cursor_mode: str | None = None
        self._peeking_icons = False
        self._pending_window_sit = False
        self._pending_window_peek = False
        self._sitting_on_window = False
        self._pending_quiet_sit = False
        self._sitting_quiet = False
        self._quiet_sit_reason: str | None = None
        self._focus_mode = "normal"
        self._focus_mode_since = time.monotonic()
        from nikki.core import settings as _settings

        self._cursor_follow_enabled = _settings.get_bool("NIKKI_CURSOR_FOLLOW")
        self._window_sit_enabled = _settings.get_bool("NIKKI_WINDOW_SIT")
        self._os_idle_napping = False
        self._pending_goal_bias: str | None = None
        self._weather_condition: str | None = None
        self._farewell_started = False
        self._bounce_start: float | None = None
        self._bounce_intensity = 1.0
        self._dancing_until = 0.0
        self._dying_until = 0.0
        self._celebrating_until = 0.0
        self._last_app_reaction = 0.0
        self._app_seen_at: dict[str, float] = {}
        self._last_teased_at = 0.0
        self._last_reaction: dict[str, float] = {}
        self._last_ambient_speech_at = 0.0
        self._last_quip_text: str | None = None
        self._presence: presence.PresenceMonitor | None = None
        self._presence_was_present = False
        self._blinking = False

        self._use_sprites = sprites.AVAILABLE
        self._action = "idle"
        self._action_frames = sprites.IDLE if self._use_sprites else []
        self._frame_index = 0
        self._frame_elapsed_ms = 0.0
        self._on_action_done: "Callable[[], None] | None" = None
        self._sitting = False
        self._stand_up_at = 0.0
        self._stood_up_at = float("-inf")
        self._forced_action: str | None = None
        self._muted_by_pose = False
        self._forced_until = 0.0
        self._sim_action: str | None = None
        self._sim_until = 0.0
        self._sim_seq_token = 0
        self._sim_sequence_name: str | None = None
        self._sim_step_caption: str | None = None
        self._night_sleeping = False
        self._init_hand_play()
        self._init_director()
        worker.bus.subscribe("behavior_mode", self._refresh_tray_tooltip)

        self._speech = SpeechBubble()
        self._chat_bar = QuickChatBar(
            on_submit=self.worker.submit_typed,
            on_voice_toggle=self._toggle_voice_from_chat_bar,
        )
        worker.bus.subscribe("state_changed", lambda status="idle", **_: self._sync_chat_bar_voice(status=status))
        worker.bus.subscribe("mute_changed", lambda **_kw: self._sync_chat_bar_voice())
        self._last_shown_speech: str | None = None
        self._performance_mood: str | None = None
        self._debug_hud = DebugHUD() if debug_log.ENABLED else None
        worker.bus.subscribe("open_day_view", lambda **_k: self._show_day_view())
        worker.bus.subscribe("open_dashboard", lambda **_k: self._show_dashboard())
        worker.bus.subscribe("notes_updated", self._refresh_day_view)
        self._interview_dashboard = None

        def _on_interview_started(config, recall_hint, total):
            self._ensure_interview_dashboard().on_interview_started(config, recall_hint, total)
            self.open_hub_page("interview")
            self.bring_to_top()
            if self._avatar_3d is not None and getattr(self._avatar_3d, "scene_ready", True):
                self._avatar_3d.raise_()

        def _on_interview_listening(**kwargs):
            self._ensure_interview_dashboard().on_interview_listening(**kwargs)
            self._apply_status("listening")

        def _on_interview_thinking(**kwargs):
            self._ensure_interview_dashboard().on_interview_thinking(**kwargs)
            self._apply_status("thinking")

        def _on_interview_ended(**kwargs):
            self._ensure_interview_dashboard().on_interview_ended(**kwargs)
            self._apply_status("idle")

        def _on_interview_cancelled(**kwargs):
            self._ensure_interview_dashboard().on_interview_cancelled(**kwargs)
            self._apply_status("idle")

        worker.bus.subscribe("interview_started", _on_interview_started)
        worker.bus.subscribe("interview_question", lambda **kw: self._ensure_interview_dashboard().on_interview_question(**kw))
        worker.bus.subscribe("interview_listening", _on_interview_listening)
        worker.bus.subscribe("interview_awaiting_extension", lambda **kw: self._ensure_interview_dashboard().on_interview_awaiting_extension(**kw))
        worker.bus.subscribe("interview_answer", lambda **kw: self._ensure_interview_dashboard().on_interview_answer(**kw))
        worker.bus.subscribe("interview_thinking", _on_interview_thinking)
        worker.bus.subscribe("interview_feedback", lambda **kw: self._ensure_interview_dashboard().on_interview_feedback(**kw))
        worker.bus.subscribe("interview_hint", lambda **kw: self._ensure_interview_dashboard().on_interview_hint(**kw))
        worker.bus.subscribe("interview_paused", lambda **kw: self._ensure_interview_dashboard().on_interview_paused(**kw))
        worker.bus.subscribe("interview_resumed", lambda **kw: self._ensure_interview_dashboard().on_interview_resumed(**kw))
        worker.bus.subscribe("interview_ended", _on_interview_ended)
        worker.bus.subscribe("interview_cancelled", _on_interview_cancelled)
        self._active_performance = None
        self._speech_hide_timer = QTimer(self)
        self._speech_hide_timer.setSingleShot(True)
        self._speech_hide_timer.timeout.connect(self._hide_speech_softly)

        self._drag_times: list[float] = []
        self._annoyed_shown = False
        self._last_tap_time = 0.0

        self.setWindowTitle("Nikki Desktop Companion")
        from nikki.ui import ui_logo

        self.setWindowIcon(ui_logo.app_icon())
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._apply_avatar_mode()
        self._snap_to_corner()
        self.setToolTip("Nikki\n• Click: Talk\n• Double-click: Type\n• Drag: Move (Hold to Pet)\n• Right-click: Actions & Settings")

        self._menu = self._build_menu()
        self.tray = self._build_tray()

        self._anim_timer = QTimer(self)
        self._anim_timer.timeout.connect(self._on_anim_tick)
        self._anim_timer.start(_ANIM_TICK_MS)

        self._gesture_check_timer = QTimer(self)
        self._gesture_check_timer.timeout.connect(self._sync_gesture_action)
        self._gesture_check_timer.timeout.connect(self._sync_hand_play_menu)
        self._gesture_check_timer.start(1_000)
        self.worker.bus.subscribe(gestures.GESTURE_CONTROL_STOPPED_EVENT, self._on_gesture_control_stopped)
        for _notice in ("gesture_paused", "gesture_resumed", "camera_lost", "camera_recovered"):
            self.worker.bus.subscribe(_notice, lambda _e=_notice, **_payload: self._on_gesture_notice(_e))

        self._wander_timer = QTimer(self)
        self._wander_timer.setSingleShot(True)
        self._wander_timer.timeout.connect(self._start_new_wander)
        self._wander_timer.start(random.randint(1_000, 4_000))

        self._blink_timer = QTimer(self)
        self._blink_timer.setSingleShot(True)
        self._blink_timer.timeout.connect(self._trigger_blink)
        self._schedule_next_blink()

        self._mood_timer = QTimer(self)
        self._mood_timer.setSingleShot(True)
        self._mood_timer.timeout.connect(self._change_mood)
        self._mood_timer.start(random.randint(*_MOOD_CHANGE_MS))

        self._quip_timer = QTimer(self)
        self._quip_timer.setSingleShot(True)
        self._quip_timer.timeout.connect(self._maybe_quip)
        self._quip_timer.start(self._next_quip_delay_ms())

        self._fidget_timer = QTimer(self)
        self._fidget_timer.timeout.connect(self._maybe_fidget)
        self._fidget_timer.start(1_000)

        self._context_timer = QTimer(self)
        self._context_timer.timeout.connect(self.worker.context.poll)
        self._context_timer.start(3_000)

        self._window_follow_timer = QTimer(self)
        self._window_follow_timer.timeout.connect(self._reposition_on_window)
        self._window_follow_timer.start(1_000)

        self._gaze_overlay = GazeCalibrationOverlay()
        worker.bus.subscribe("gaze_calibration_target", self._gaze_overlay.show_target)
        worker.bus.subscribe("gaze_calibration_done", self._on_gaze_calibration_done)
        self._coaching_overlay = CoachingOverlay()
        worker.bus.subscribe("coaching_overlay_show", self._coaching_overlay.show_item)
        worker.bus.subscribe("coaching_overlay_clear", self._coaching_overlay.clear_items)
        worker.bus.subscribe("coaching_overlay_config", self._coaching_overlay.apply_config)
        worker.bus.subscribe("kill_switch_triggered", self._coaching_overlay.on_kill_switch)
        worker.bus.subscribe("hud_pin_changed", self._on_hud_pin_changed)
        self._double_esc_monitor = self._init_double_esc_monitor()
        self._clause_listener = self._init_clause_listener()
        self._live_controls_started = False
        self._task_stream_active = False
        worker.bus.subscribe("agent_task", self._on_bus_clause_gate)
        worker.bus.subscribe("everyday_steps", self._on_bus_clause_gate)
        worker.bus.subscribe("state_changed", self._on_bus_clause_gate)
        worker.bus.subscribe("mute_changed", self._on_bus_clause_gate)
        worker.bus.subscribe("kill_switch_triggered", self._on_bus_clause_gate)
        if _safe_bool_setting("NIKKI_HUD_PINNED", False):
            self._on_hud_pin_changed(pinned=True)
        worker.bus.subscribe("accessibility_changed", self._sync_accessibility_ui)
        worker.bus.subscribe("open_accessibility_wizard", lambda **_k: self._show_accessibility_wizard())
        worker.bus.subscribe("open_model_downloader", lambda **_k: self._show_model_downloader())
        self._sync_accessibility_ui()

        from nikki.ui import ui_onboarding
        if ui_onboarding.needs_onboarding():
            QTimer.singleShot(1500, self.start_onboarding)
        elif ui_setup.needs_setup():
            QTimer.singleShot(2500, self._show_setup)

        self._init_agenda()

        if presence.enabled():
            self.set_presence_scan(True)

        self._top_timer = QTimer(self)
        self._top_timer.timeout.connect(self._keep_on_top)
        self._top_timer.start(_TOP_CHECK_MS)

        self._aside_timer = QTimer(self)
        self._aside_timer.timeout.connect(self._check_dialogs)
        self._aside_timer.start(ui_step_aside.CHECK_MS)

        QTimer.singleShot(25_000, self._run_initial_routine_phase)

    def set_presence_scan(self, on: bool) -> None:
        monitor = getattr(self, "_presence", None)
        if on and monitor is None:
            from nikki.core import packs

            if not packs.installed("camera"):
                from nikki.ui import ui_packs

                ui_packs.offer(None, "camera", lambda: self.set_presence_scan(True))
                return
            self._presence = presence.PresenceMonitor(
                detector=lambda: presence._detect_face_once(
                    gestures=self.worker.state.hand_play if self.worker.state.hand_play.running else self.worker.state.gestures
                ),
                skip_if=lambda: vision_games.camera_busy,
            )
            self._presence.start()
            self.worker.context.attach_presence(self._presence)
        elif not on and monitor is not None:
            self._presence = None
            self.worker.context.attach_presence(None)
            threading.Thread(target=monitor.stop, name="presence-stop", daemon=True).start()

    def _run_initial_routine_phase(self) -> None:
        routine_sched = getattr(self.worker.state, "routine", None)
        if routine_sched is None or not hasattr(routine_sched, "current_phase"):
            return
        if self.status != "idle" or self._drag_offset is not None or self._forced_action is not None:
            return
        self._on_routine_phase_changed(to_phase=routine_sched.current_phase())


    def _on_gaze_calibration_done(self, ok: bool = False, reason: str | None = None, **_ignored) -> None:
        """M5: hide the dots and say how it went -- a direct reply to the
        user's "calibrate my eyes", so spoken now, not via the agenda."""
        self._gaze_overlay.finish()
        threading.Thread(target=tts.say, args=(_gaze_calibration_line(ok, reason),), daemon=True).start()

    def _sync_chat_bar_voice(self, status: str | None = None) -> None:
        chat_bar = getattr(self, "_chat_bar", None)
        if chat_bar is None or not hasattr(chat_bar, "set_voice_active"):
            return
        cur_status = status if isinstance(status, str) else getattr(self, "status", "idle")
        muted = bool(getattr(getattr(self.worker, "state", None), "muted", False))
        chat_bar.set_voice_active(cur_status == "listening", muted=muted)

    def _toggle_voice_from_chat_bar(self) -> None:
        if getattr(self.worker, "_listening", False):
            stt.finish_listen()
            return
        if tts.is_speaking() or tts.is_busy():
            tts.stop_speaking(source="tap")
        _unmute_for_user(self.worker.state)
        if getattr(self, "status", "idle") == "idle":
            self._on_tapped()
        else:
            self.worker.submit_tap()

    def _on_hud_pin_changed(self, pinned: bool = False, **_ignored) -> None:
        try:
            from nikki.ui import ui_task_chip

            ui_task_chip.sync_pinned_hud(bool(pinned))
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ui.bubble:1725", _nikki_exc)

    def _on_double_esc(self) -> None:
        try:
            from nikki.agent import control as agent_control

            _ok, msg = _stop_everything_compat(agent_control, self.worker.state, "double_esc")
        except Exception:
            msg = ""
        overlay = getattr(self, "_coaching_overlay", None)
        if overlay is not None:
            if hasattr(self, "_ui_dispatch"):
                try:
                    self._ui_dispatch.emit(overlay.on_kill_switch)
                except RuntimeError:
                    overlay.on_kill_switch()
            else:
                overlay.on_kill_switch()
        if msg:
            threading.Thread(target=tts.say, args=(msg,), daemon=True).start()

    def _init_double_esc_monitor(self):
        try:
            from nikki.interaction.kill_hotkey import DoubleEscMonitor
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ui.bubble:1750", _nikki_exc)
            return None
        try:
            monitor = DoubleEscMonitor(
                on_trigger=self._on_double_esc,
                window_ms=400,
                enabled_fn=lambda: _safe_bool_setting("NIKKI_DOUBLE_ESC_KILL", True),
            )
            app = QApplication.instance()
            if app is not None and hasattr(monitor, "install_qt_filter"):
                monitor.install_qt_filter(app)
            return monitor
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ui.bubble:1762", _nikki_exc)
            return None

    def _on_streaming_clause(self, text: str, clause_idx: int = 0, is_final: bool = False) -> None:
        cleaned = str(text or "").strip()
        if not cleaned or not _safe_bool_setting("NIKKI_STREAM_CLAUSES", True):
            return
        state = getattr(self.worker, "state", None)
        if state is not None and getattr(state, "muted", False):
            return
        is_int = getattr(follow_up, "is_live_interrupt", None)
        if callable(is_int) and is_int(cleaned):
            return
        try:
            from nikki.agent import control as agent_control

            has_active = hasattr(agent_control, "active_runner") and agent_control.active_runner() is not None
            if not has_active and follow_up.wake_word_enabled() and clause_idx == 0:
                if not follow_up.matches_wake_word(cleaned):
                    return
                cleaned = follow_up.strip_wake_word(cleaned).strip()
                if not cleaned:
                    return
            from nikki.automation.commands import needs_complete_memory_turn

            if needs_complete_memory_turn(state, cleaned):
                return
            if clause_idx == 0 and hasattr(agent_control, "prewarm"):
                agent_control.prewarm(state)
            if hasattr(agent_control, "early_start_or_append"):
                agent_control.early_start_or_append(state, cleaned, finalize=bool(is_final), source="voice")
                return
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ui.bubble:1794", _nikki_exc)
        if is_final:
            self.worker.submit_command(cleaned)

    def _on_streaming_interrupt(self, text: str) -> None:
        raw = str(text or "").strip()
        if not raw:
            return
        if follow_up.wake_word_enabled() and not follow_up.matches_wake_word(raw) and not stt.something_to_stop():
            return
        state = getattr(self.worker, "state", None)
        try:
            from nikki.agent import control as agent_control
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ui.bubble:1808", _nikki_exc)
            return
        classify = getattr(follow_up, "classify_live_interrupt", None)
        kind = classify(raw) if callable(classify) else None
        if kind == "stop":
            _stop_everything_compat(agent_control, state, "voice_stream")
        elif kind == "pause" and hasattr(agent_control, "pause"):
            agent_control.pause()
        elif kind == "undo" and hasattr(agent_control, "undo_last"):
            agent_control.undo_last(state)
        elif kind == "go_back" and hasattr(agent_control, "go_back"):
            agent_control.go_back(state)
        elif kind is None:
            cmd = raw.lower()
            if any(w in cmd for w in ("stop", "cancel", "abort")):
                _stop_everything_compat(agent_control, state, "voice_stream")
            elif "pause" in cmd and hasattr(agent_control, "pause"):
                agent_control.pause()
            elif ("undo" in cmd or "revert" in cmd) and hasattr(agent_control, "undo_last"):
                agent_control.undo_last(state)
            elif "go back" in cmd and hasattr(agent_control, "go_back"):
                agent_control.go_back(state)

    def _init_clause_listener(self):
        try:
            from nikki.interaction.streaming_stt import ClauseStreamListener
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ui.bubble:1834", _nikki_exc)
            return None
        try:
            listener = ClauseStreamListener(
                on_clause=self._on_streaming_clause,
                on_interrupt=self._on_streaming_interrupt,
                bus=getattr(self.worker, "bus", None),
                enabled_fn=lambda: _safe_bool_setting("NIKKI_STREAM_CLAUSES", True),
            )
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ui.bubble:1843", _nikki_exc)
            return None
        self.worker.clause_stream_running = lambda: bool(getattr(self._clause_listener, "running", False))
        return listener

    def _should_stream_clauses(self) -> bool:
        if not _safe_bool_setting("NIKKI_STREAM_CLAUSES", True):
            return False
        state = getattr(self.worker, "state", None)
        if state is not None and getattr(state, "muted", False):
            return False
        if getattr(self.worker, "_listening", False) or getattr(self.worker, "_in_conversation", False):
            return True
        if getattr(self, "_task_stream_active", False):
            return True
        try:
            from nikki.agent import control as agent_control

            if hasattr(agent_control, "active_runner") and agent_control.active_runner() is not None:
                return True
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ui.bubble:1863", _nikki_exc)
        return False

    def _on_bus_clause_gate(self, **payload) -> None:
        ev_type = payload.get("type")
        if ev_type == "started":
            self._task_stream_active = True
        elif ev_type == "finished" or "via" in payload:
            self._task_stream_active = False
        elif ev_type in ("step", "progress", "approval"):
            self._task_stream_active = True
        self.sync_clause_listener()

    def sync_clause_listener(self) -> None:
        listener = getattr(self, "_clause_listener", None)
        if listener is None or not getattr(self, "_live_controls_started", False):
            return
        try:
            if self._should_stream_clauses():
                if not getattr(listener, "running", False) and listener.start():
                    monitor = getattr(self.worker, "wake_monitor", None)
                    if monitor is not None:
                        monitor.interrupt()
            elif getattr(listener, "running", False):
                listener.stop()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ui.bubble:1889", _nikki_exc)

    def start_live_controls(self) -> None:
        self._live_controls_started = True
        if getattr(self, "_double_esc_monitor", None) is not None:
            try:
                self._double_esc_monitor.start()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("ui.bubble:1897", _nikki_exc)
        self.sync_clause_listener()

    def stop_live_controls(self) -> None:
        self._live_controls_started = False
        if getattr(self, "_double_esc_monitor", None) is not None:
            try:
                self._double_esc_monitor.stop()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("ui.bubble:1906", _nikki_exc)
        if getattr(self, "_clause_listener", None) is not None:
            try:
                self._clause_listener.stop()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("ui.bubble:1911", _nikki_exc)
        overlay = getattr(self, "_coaching_overlay", None)
        if overlay is not None:
            try:
                overlay.close()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("ui.bubble:1917", _nikki_exc)

    def _ensure_interview_dashboard(self) -> InterviewPage:
        """Lazily build and wire the Hub Interview page on first use."""
        if self._interview_dashboard is not None:
            return self._interview_dashboard
        from nikki.interaction import stt as _stt, tts as _tts

        worker = self.worker
        page = InterviewPage()
        page.set_command_callback(worker.submit_command)

        def _on_extend():
            worker.state.interview_extend_event.set()

        def _on_done():
            worker.state.interview_done_event.set()
            _stt.finish_listen()

        def _on_repeat():
            worker.state.interview_repeat_event.set()
            _tts.stop_speaking()
            _tts.clear_interrupt()
            _stt.cancel_listen()

        def _on_stop():
            worker.state.interview_stop_event.set()
            _tts.stop_speaking()
            _tts.clear_interrupt()
            _stt.cancel_listen()

        def _on_skip():
            worker.state.interview_skip_event.set()
            _tts.stop_speaking()
            _tts.clear_interrupt()
            _stt.cancel_listen()

        def _on_hint():
            # The question keeps playing; the hint comes once the mic would open.
            worker.state.interview_hint_event.set()
            _stt.cancel_listen()

        def _on_pause():
            worker.state.interview_pause_event.set()
            _tts.stop_speaking()
            _tts.clear_interrupt()
            _stt.cancel_listen()

        def _on_typed(text):
            worker.state.interview_typed_answers.put(text)
            _stt.cancel_listen()

        page.set_extend_requested_callback(_on_extend)
        page.set_done_requested_callback(_on_done)
        page.set_repeat_requested_callback(_on_repeat)
        page.set_stop_requested_callback(_on_stop)
        page.set_skip_requested_callback(_on_skip)
        page.set_hint_requested_callback(_on_hint)
        page.set_pause_requested_callback(_on_pause)
        page.set_typed_answer_callback(_on_typed)
        page.set_level_source(lambda: getattr(self.level_meter, "level", 0.0))
        self._interview_dashboard = page
        return page

    def closeEvent(self, event) -> None:
        self.stop_live_controls()
        view = getattr(self, "_avatar_3d_view", None)
        if view is not None:
            if hasattr(view, "cancel_load"):
                view.cancel_load()
            try:
                view.close()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("ui.bubble:1990", _nikki_exc)
        super().closeEvent(event)

    def set_avatar_visible(self, visible: bool) -> None:
        """Toggle desktop avatar (Bubble + 3D view) visibility cleanly."""
        self.setVisible(visible)

    def setVisible(self, visible: bool) -> None:
        super().setVisible(visible)
        if hasattr(self, "_avatar_3d_view") and self._avatar_3d_view is not None:
            if visible and getattr(self.worker.state.appearance, "avatar_mode", "3d") == "3d":
                self._avatar_3d = self._avatar_3d_view
                self._avatar_3d.sync_to_companion()
                if getattr(self._avatar_3d, "scene_ready", True):
                    self._avatar_3d.show()
                    self._avatar_3d.raise_()
            else:
                self._avatar_3d_view.hide()
        if not visible and hasattr(self, "_wander_timer"):
            self._wander_timer.stop()
        elif visible and hasattr(self, "_wander_timer"):
            self._pause_before_wandering()

    def open_app_window(self) -> None:
        from nikki.ui import ui_toast
        from nikki.ui.ui_app_window import NikkiAppWindow
        note = ui_toast.busy("Opening Nikki Hub…") if NikkiAppWindow._instance is None else None
        win = NikkiAppWindow.get_instance(bubble=self, worker=self.worker)
        win.show()
        win.raise_()
        win.activateWindow()
        if note is not None:
            note.dismiss()

    def start_onboarding(self) -> None:
        """First start: the setup window on its own. It asks for everything,
        so no second form follows, and it leaves Nikki free to be dragged."""
        from nikki.ui import ui_onboarding

        ui_onboarding.open_wizard(self, on_closed=self.open_app_window)


_GAZE_CALIBRATION_RESULT_LINES = {
    None: "Done. Your eyes are calibrated.",
    "cancelled": "Okay, I stopped the eye calibration.",
    "no_eye_movement": "I couldn't see your eyes move between the dots, so I kept the old calibration. "
                       "Try again with better light on your face.",
}


def _gaze_calibration_line(ok: bool, reason: str | None) -> str:
    if ok:
        return _GAZE_CALIBRATION_RESULT_LINES[None]
    return _GAZE_CALIBRATION_RESULT_LINES.get(
        reason, "I lost sight of your eyes on one of the dots, so I kept the old calibration. Try again?"
    )


def _warm_up_speech() -> None:
    from nikki.core import resources
    from nikki.interaction import stt, tts

    print("Nikki: Pre-warming voice & speech services...", flush=True)
    stt.preload()
    if not resources.tiny_machine() and (not resources.is_low() or tts.voice_backend() in ("kokoro", "light")):
        tts._ensure_worker()


def _router_enabled() -> bool:
    from nikki.ai import request_router

    return request_router.enabled()


def _warm_up_router() -> None:
    from nikki.ai import request_router

    request_router.warm()


def _build_warmup_scheduler():
    from nikki.core import warmup_scheduler

    scheduler = warmup_scheduler.WarmupScheduler()
    scheduler.add(warmup_scheduler.WarmupStage("speech", _warm_up_speech))
    brain_prep = warmup_scheduler.consume_brain_prep_hook()
    if brain_prep is not None:
        scheduler.add(warmup_scheduler.WarmupStage("brain_setup", brain_prep))
    scheduler.add(
        warmup_scheduler.WarmupStage(
            "router",
            _warm_up_router,
            skip_if=lambda: brain_prep is not None or not _router_enabled(),
        )
    )
    return scheduler


def _wire_bus_to_local_api(worker, server) -> None:
    bus = getattr(worker, "bus", None)
    app = getattr(server, "app", None)
    app_state = getattr(app, "state", None)
    attach_bus = getattr(app_state, "attach_bus", None)
    if bus is not None and callable(attach_bus):
        attach_bus(bus)
    attach_chat = getattr(app_state, "attach_chat_handler", None)
    chat_turn = getattr(worker, "chat_turn", None)
    if callable(attach_chat) and callable(chat_turn):
        attach_chat(chat_turn)
    ensure = getattr(app_state, "ensure_listeners", None)
    if bus is not None and callable(ensure):
        bus.subscribe("agent_task", lambda **_kw: ensure())


def start_local_api(worker=None):
    """Start the loopback API server for standalone bubble.run(), or wire bus if already running."""
    if os.environ.get("NIKKI_LOCAL_API", "true").strip().lower() in ("0", "false", "no", "off"):
        return None
    try:
        from nikki.api.app import get_local_api_server, start_local_api as _start_api

        existing = get_local_api_server()
        if existing is not None:
            _wire_bus_to_local_api(worker, existing)
            return None
        srv = _start_api()
        if srv is not None:
            _wire_bus_to_local_api(worker, srv)
            print(f"Nikki: local API listening on http://{srv.host}:{srv.port}", flush=True)
        return srv
    except Exception as exc:
        print(f"Nikki: local API unavailable ({exc})", flush=True)
        return None


def stop_local_api(server) -> None:
    if server is None:
        return
    try:
        from nikki.api.app import stop_local_api as _stop_api

        _stop_api(server)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ui.bubble:2133", _nikki_exc)


def run() -> None:
    lifecycle.set("application", State.INITIALIZING)
    try:
        _run_application()
    except BaseException as exc:
        lifecycle.set("application", State.FAILED, error=exc)
        raise
    lifecycle.set("application", State.STOPPED)


def _run_application() -> None:
    os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.window=false")
    try:
        from PySide6.QtGui import QSurfaceFormat
        _fmt = QSurfaceFormat()
        _fmt.setAlphaBufferSize(8)
        _fmt.setDepthBufferSize(24)
        _fmt.setStencilBufferSize(8)
        from nikki.core import resources
        _fmt.setSamples(resources.pick(low=0, balanced=4))
        _fmt.setSwapInterval(1)
        QSurfaceFormat.setDefaultFormat(_fmt)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ui.bubble:2159", _nikki_exc)
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    from nikki.ui import ui_logo, ui_material

    ui_logo.install(app)
    ui_material.install(app)

    bus = EventBus()
    worker = CommandWorker(bus)
    sprites.set_skin(worker.state.appearance.skin_name)

    from nikki.ui import ui_splash, ui_toast

    ui_toast.install()
    ui_splash.step("Drawing Nikki…", 70)
    print("Nikki: Initializing companion window & 3D avatar viewport...", flush=True)
    bubble = Bubble(worker)
    print(f"Nikki: Showing companion window at desktop coordinates ({bubble.x()}, {bubble.y()}) [size {bubble.width()}x{bubble.height()}]...", flush=True)
    bubble.show()
    bubble.bring_to_top()
    bubble.raise_()
    bubble.activateWindow()
    from nikki.core import settings

    open_hub = "--app" in sys.argv or "--hub" in sys.argv or settings.get_bool("NIKKI_OPEN_APP")
    ui_splash.finish()

    from nikki.ui import ui_onboarding
    if not ui_onboarding.needs_onboarding():
        from nikki.ui.ui_permissions_dialog import prompt_permissions_if_needed
        prompt_permissions_if_needed(parent=bubble)

    worker.start()
    print(f"Nikki: 3D avatar window visible at screen position ({bubble.x()}, {bubble.y()}) [size {bubble.width()}x{bubble.height()}]", flush=True)
    bubble.talk_hotkey_pressed.connect(bubble._on_talk_hotkey)
    bubble._talk_hotkey = talk_hotkey.TalkHotkey(bubble.talk_hotkey_pressed.emit, talk_hotkey.spec_from_env())
    if bubble._talk_hotkey.start():
        print(f"Nikki: press {talk_hotkey.display(bubble._talk_hotkey.spec)} anywhere to talk", flush=True)
    elif bubble._talk_hotkey.spec:
        print(f"Nikki: talk hotkey not available ({bubble._talk_hotkey.status})", flush=True)

    def _stop_all_from_hotkey() -> None:
        from nikki.agent import control as agent_control

        _ok, msg = agent_control.stop_everything(via="hotkey")
        tts.say(msg)

    bubble._stop_hotkey = talk_hotkey.TalkHotkey(
        _stop_all_from_hotkey, talk_hotkey.spec_from_env(talk_hotkey.STOP_ENV, talk_hotkey.STOP_DEFAULT),
        talk_hotkey.STOP_HOTKEY_ID, "stop")
    if bubble._stop_hotkey.start():
        print(f"Nikki: press {talk_hotkey.display(bubble._stop_hotkey.spec)} anywhere to stop every task", flush=True)
    bubble.start_live_controls()
    ui_onboarding.resume_downloads()
    if open_hub and not ui_onboarding.needs_onboarding():
        QTimer.singleShot(0, bubble.open_app_window)
    warmup = _build_warmup_scheduler()
    bubble._warmup_scheduler = warmup
    key = talk_hotkey.display(bubble._talk_hotkey.spec) if bubble._talk_hotkey.status.startswith("on") else ""
    ui_toast.show("Nikki is ready", f"Press {key} or click her to talk." if key else "Click her to talk, or right-click for more.",
                  "check", "green")
    bus.subscribe("quit_requested", bubble.request_quit)

    signal.signal(signal.SIGINT, lambda *_args: bubble.request_quit())

    worker.orchestrator.schedule.start()

    def _shutdown_avatar_3d() -> None:
        view = getattr(bubble, "_avatar_3d_view", None)
        if view is not None:
            if hasattr(view, "cancel_load"):
                view.cancel_load()
            try:
                view.close()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("ui.bubble:2235", _nikki_exc)

    from nikki.core import health_notifications

    api_server = start_local_api(worker)
    health_notifications.start_monitor(
        is_busy=lambda: health_notifications.should_defer_for_worker(worker),
    )
    app.aboutToQuit.connect(warmup.cancel)
    app.aboutToQuit.connect(bubble.stop_live_controls)
    app.aboutToQuit.connect(_shutdown_avatar_3d)
    app.aboutToQuit.connect(health_notifications.stop_monitor)
    app.aboutToQuit.connect(lambda: stop_local_api(api_server))
    app.aboutToQuit.connect(worker.submit_quit)
    QTimer.singleShot(400, warmup.start)
    try:
        lifecycle.set("application", State.RUNNING)
        app.exec()
    finally:
        warmup.cancel()
        bubble.stop_live_controls()
        _shutdown_avatar_3d()
        health_notifications.stop_monitor()
        stop_local_api(api_server)
