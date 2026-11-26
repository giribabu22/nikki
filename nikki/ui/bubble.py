"""Floating desktop pet / tap-to-talk bubble. This is now Nikki's only entry
point -- the old console wake-word loop (always-listening, which is why the
mic indicator used to flicker on/off every few seconds) is gone. The mic
only opens for the few seconds after you tap the pet; everything else it
does (wandering, blinking, mood, idle remarks) is purely visual/audio output,
never something that opens the microphone.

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
    nikki/audio_level.py off actual mic input); while thinking it glows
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

Playwright's sync API is thread-affine: whatever thread creates the browser
is the *only* thread ever allowed to touch it again, or you get
`greenlet.error: Cannot switch to a different thread`. So there is exactly
one persistent background thread (BrowserWorker) that owns the Browser
instance and processes every job that might touch it -- taps, the periodic
battery/meeting check, and shutdown -- serialized through a queue, in the
order they arrive. Nothing else is allowed to call browser/web_actions code.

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

import os
import queue
import random
import signal
import sys
import threading
import time
from datetime import datetime

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication, QWidget

from nikki.ai import agenda, mood_weighting, threads
from nikki.automation import web_actions
from nikki.avatar import reactions, sprites
from nikki.companion import dev_watch, music_sense, notifications, reminders, session_watch, special_days, weather_watch
from nikki.core import debug_log
from nikki.interaction import audio_duck, face_auth, follow_up, stt, talk_hotkey, tts, voice_interrupt
from nikki.perception import proactive_vision
from nikki.perception import gestures, presence, vision_games, win32_windows, window_watch
from nikki.perception.audio_level import LevelMeter
from nikki.perception.cursor_play import CursorPlayDetector
from nikki.companion.battery import BatteryMonitor
from nikki.automation.browser import Browser, BrowserUnavailable, LazyBrowser
from nikki.core.bus import EventBus
from nikki.automation.commands import handle
from nikki.core.config import AUTH_REQUIRED
from nikki.ai.context import DesktopContext, activity_insights_enabled
from nikki.mind import day_plan as day_plan_module
from nikki.mind import insights as insights_module
from nikki.mind import triggers as suggestions_module
from nikki.mind import situation as situation_module
from nikki.core.orchestrator import CompanionOrchestrator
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
from nikki.ui.ui_gaze_calibration import GazeCalibrationOverlay
from nikki.ui import ui_setup
from nikki.ui.ui_interview_dashboard import InterviewDashboard
from nikki.ui.ui_chat_bar import QuickChatBar
from nikki.ui.ui_speech import SpeechBubble, SpeechMixin, _SPEECH_DISPLAY_MAX_S, _SPEECH_DISPLAY_MIN_S, _SPEECH_DISPLAY_PAD_S, _speech_display_seconds
from nikki.ui.ui_perch import PerchMixin
from nikki.ui.ui_wander import WanderMixin, _MOOD_CHANGE_MS

_REAUTH_INTERVAL_S = 600  # re-check identity if it's been this long since last confirmed
# A tap this soon after the last exchange continues the conversation --
# no fresh greeting, the same way a person doesn't say hello again
# thirty seconds in.
_GREETING_QUIET_S = 90.0
_FOCUS_END_TTL_S = 600.0  # "I'm back" is stale after ten minutes
_SPECIAL_DAY_TTL_S = 6 * 3600.0  # a birthday line can wait for a lull, but not past the day
# What a tap says when its listen came back empty (keyed by stt.last_status)
# -- silence used to look exactly like being ignored, whether the mic heard
# nothing at all or heard words it couldn't make out. A network failure is
# already spoken by stt itself.
_NOTHING_HEARD_LINES = {
    "silence": "I didn't hear anything.",
    "unclear": "Sorry, I didn't catch that.",
    "no_mic": "I can't find a working microphone.",
}
_STILL_LOADING_LINE = "Give me a moment, I'm still loading my ears."
# How long a tap waits for you to start talking (was 5 s: people pause to
# think, or start while still turning to the mic), then one retry.
_TAP_LISTEN_S = 8.0
_TAP_RETRY_S = 6.0
_STILL_LISTENING_LINE = "I'm listening."
# How long one tapped sentence may run. Recognition is local now, so the old
# 6 s cap (which cut longer sentences off mid-word) can go; the phrase still
# ends on the first real pause, so short commands stay as quick as before.
_TAP_PHRASE_S = 15.0

# How often the pet checks that no other program's always-on-top window is
# covering her (Bubble._keep_on_top).
_TOP_CHECK_MS = 2000


# Guards BrowserWorker._typed_waiting (the chat bar's Qt thread adds, the
# worker thread takes away).
_TYPED_LOCK = threading.Lock()


def _unmute_for_user(state) -> None:
    """Tapping or typing is the user asking to talk, so it lifts a mute or
    focus timer -- except a meeting's mute, which holds until the meeting
    ends (ui_agenda) so she never speaks up on a call."""
    if getattr(state, "muted_by_meeting", False):
        return
    state.muted = False
    state.focus_until = None


class BrowserWorker:
    """Owns the one Playwright Browser instance and its OS thread. All
    browser-touching work goes through submit(); nothing else may call
    Browser()/web_actions/commands.handle directly."""

    def __init__(self, bus: EventBus) -> None:
        self.bus = bus
        self._jobs: "queue.Queue[tuple]" = queue.Queue()
        self.state = NikkiState()
        self.state.bus = bus
        self.orchestrator = CompanionOrchestrator(self.state, bus, submit_tick=self.submit_tick)
        self.state.orchestrator = self.orchestrator
        # Keep listening after she answers (follow_up.py); the menu toggles it.
        self.conversation_mode = follow_up.enabled_by_default()
        self._in_conversation = False
        self._question_pending = False
        self._listening = False
        # Every spoken line, whoever speaks it, lands in the conversation
        # history and the session journal (via nikki_said).
        tts.add_said_listener(self.state.record_spoken)
        # Character 2.0 gesture pipeline: gesture control publishes
        # "hand_frame" (nikki/hand_frame.py) on every processed camera frame
        # once running, so other features can subscribe instead of opening
        # their own camera/MediaPipe session -- see gestures.py's
        # attach_bus() docstring for why this can't happen at construction.
        self.state.gestures.attach_bus(bus)
        self.state.hand_play.attach_bus(bus)
        # Phase 1: the Needs vector hooks the same bus events (tap, ignored,
        # drag/teased, game_win) plus the 60s background tick for drift -- so
        # no per-event direct calls were added to ui.py.
        self.state.needs.subscribe_to(bus)
        # Phase 3: track when the sensor events (music / notification /
        # battery_low) last fired so the mood engine can weigh recent context.
        self.state.recent_events.subscribe_to(bus)
        # The emotion engine (nikki/ai/emotion_engine.py): every rule event
        # -- tap/praise/game_win/teased/... -- both tilts the drift (its
        # bias tracker, Character 2.0 Phase 2) and can cause an immediate
        # reaction. Each update is republished as "emotion_update".
        self._wire_emotion()
        self.state.daily_life.subscribe_to(bus)
        self.state.relationship_memory.subscribe_to(bus)
        self.state.episodic_memory.subscribe_to(bus)
        self.state.journal.subscribe_to(bus)
        self.state.suggestions.subscribe_to(bus)
        self.state.threads.attach_bus(bus)
        # M2: subscribed before Bubble's agenda beats, so availability is
        # already up to date when a lock/idle event triggers one.
        self.state.agenda.attach_bus(bus)
        self.state.notes.attach_bus(bus)
        self.state.accessibility.attach_bus(bus)
        self.state.availability.subscribe_to(bus)
        # Phase 5: the memory engine logs app_focused/tap/game_win events and
        # is analyzed on the 60s tick to learn routines (habit_detected
        # events drive its speech reactions).
        self.state.memory.subscribe_to(bus)
        # Phase 7: the routine scheduler publishes routine_transition on the
        # bus (its check() runs on the 60s tick below) -- the bus reference
        # is all it needs, no subscriptions of its own.
        self.state.routine.subscribe_to(bus)
        # Daily-help: the session tracker publishes break_suggested off the
        # same 60s tick once a continuous session runs past the configured
        # interval; Bubble speaks the nudge (see _on_break_suggested).
        self.state.session.subscribe_to(bus)
        self.state.daily_announcer.subscribe_to(bus)
        self.state.uptime_watcher.subscribe_to(bus)
        # The "exit"/"quit" voice command (commands.py) runs on this worker
        # thread, so it can't call QApplication.quit() directly -- routed
        # through the bus to land back on the Qt thread, same as
        # state_changed above. run() subscribes this to app.quit, which then
        # fires aboutToQuit -> submit_quit(), the same cleanup path the
        # tray's Quit action uses.
        self.state.on_quit = lambda: bus.publish("quit_requested")
        # A nod/shake answering a question (gestures.py) runs through the
        # same job queue as a spoken answer.
        bus.subscribe("head_answer", lambda answer, **_: self.submit_command(answer))
        # She asked you something on her own: listen for the answer (follow_up.py).
        bus.subscribe("thread_opened", self._on_thread_opened)
        bus.subscribe("question_asked", self._on_question_asked)
        self.level_meter = LevelMeter()
        self.state.level_meter = self.level_meter
        self._battery = BatteryMonitor()
        self.music = music_sense.MusicMonitor()
        self.notifications = notifications.NotificationMonitor()
        # Phase 12: watches for visible windows moving/resizing and
        # publishes window_moved (lose-balance/slide reaction). Inert off
        # Windows, same degrade shape as window_avoid.py.
        self.window_watch = window_watch.WindowMoveWatcher(bus)
        # OS session awareness: screen lock/unlock, waking from sleep, and
        # input-idle time. Same degrade-off-Windows shape as the other
        # watchers; publishes session_locked/session_woke/idle_state.
        self.session_watch = session_watch.SessionWatcher(bus)
        # Dev-workflow delight: build success/failure (a configured status
        # file) and downloads-completed (opt-in folder watch). Inert with
        # zero cost unless the user configures NIKKI_BUILD_STATUS_FILE and/
        # or NIKKI_DOWNLOAD_WATCH=true.
        self.dev_watch = dev_watch.DevWatcher(bus)
        # Weather-driven visuals (umbrella on rain, sunglasses when sunny).
        # Effectively opt-in: only starts if NIKKI_HOME_LOCATION is set
        # (same requirement the morning briefing already has).
        self.weather_watch = weather_watch.WeatherWatcher(bus)
        # Opt-in (NIKKI_PROACTIVE_VISION): an unprompted look at the window
        # you're working in; its remarks reach the pet as
        # "proactive_vision_insight" and go through the ambient arbiter.
        self.proactive_vision = proactive_vision.ProactiveVisionMonitor(bus)
        # Phase 4: one aggregation point for the pet's sensors -- ui.py reads
        # and reacts through worker.context instead of touching each monitor
        # directly (DesktopContext owns references; it never re-polls them).
        self.context = DesktopContext(
            bus, music=self.music, notifications=self.notifications, battery=self._battery
        )
        self._thread = threading.Thread(target=self._run, daemon=True)
        # main.py already confirmed identity once before the pet ever
        # appeared -- count that as the first verification rather than
        # forcing an immediate second check on the very first tap.
        self._last_auth_time = time.monotonic()
        # Whether you may have left the desk since the last verification
        # (input idle, or a lock). A tap from someone who never left isn't
        # re-checked, however long ago the last check was.
        self._away_since_auth = False
        bus.subscribe("idle_state", self._on_auth_idle)
        bus.subscribe("session_locked", self._on_auth_lock)
        bus.subscribe("session_woke", lambda **_: setattr(self, "_away_since_auth", True))
        # When the last listen->respond cycle finished (monotonic); see
        # _should_greet.
        self._last_exchange_at = float("-inf")
        self._light_tick_lock = threading.Lock()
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
        self._jobs.put(("tap",))

    def submit_typed(self, phrase: str) -> None:
        """The chat bar: what they typed cuts in now. Her speech stops, an
        open mic closes (stt.cancel_listen), no follow-up mic opens in the
        meantime (_typed_pending), and the typed line runs next. Typed and
        spoken turns share one conversation history, so switching between
        them mid-conversation loses nothing."""
        _unmute_for_user(self.state)
        with _TYPED_LOCK:
            self._typed_waiting = getattr(self, "_typed_waiting", 0) + 1
        if tts.is_speaking() or tts.is_busy():
            tts.stop_speaking(source="typed")
        stt.cancel_listen()
        self._jobs.put(("command", phrase, "typed"))

    def _typed_pending(self) -> bool:
        """A typed line is waiting: don't open the mic in front of it."""
        return getattr(self, "_typed_waiting", 0) > 0

    def submit_command(self, phrase: str) -> None:
        """Menu-triggered command (e.g. the Games submenu) -- runs `phrase`
        through the exact same handle() path a tapped voice command does,
        just skipping the initial mic listen that would normally produce
        it. Any follow-up listening the command itself does (a game asking
        for your next move) goes through the real mic, same as always."""
        self._jobs.put(("command", phrase))

    def submit_tick(self) -> None:
        """The 60 s timer. The browser steps queue like any job, but everything
        else runs now on its own thread: while a conversation, game or
        interview holds the worker, reminders and housekeeping must not wait."""
        self._jobs.put(("tick",))
        if not self._light_tick_lock.acquire(blocking=False):
            return  # the last one is still running; skip rather than pile up

        def run() -> None:
            try:
                self._lightweight_tick()
            except Exception as exc:  # one bad tick must not stop the next
                print(f"Nikki: background tick failed ({type(exc).__name__}: {exc})", flush=True)
            finally:
                self._light_tick_lock.release()

        threading.Thread(target=run, name="nikki-tick", daemon=True).start()

    def submit_quit(self) -> None:
        self._jobs.put(("quit",))
        self._thread.join(timeout=10)

    def _run(self) -> None:
        self.music.start()
        self.notifications.start()
        self.context.start()
        self.window_watch.start()
        self.session_watch.start()
        self.dev_watch.start()
        self.weather_watch.start()
        self.proactive_vision.start()
        # Chromium launches on the first job that actually needs a page (see
        # LazyBrowser) -- reminders, chat, games and system commands never
        # wait on it, and keep working if it can't start at all.
        browser = LazyBrowser()
        # Measure the room's background noise once, here -- a moment nobody
        # is talking to Nikki yet -- instead of at the start of every listen,
        # where it swallowed prompt answers (see stt.py's module docstring).
        audio_duck.restore_leftovers()  # volumes a crash mid-listen left lowered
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
            self.orchestrator.perform("Hi! I'm here -- tap me whenever you want to talk.", "happy")

        while True:
            kind, *rest = self._jobs.get()
            if kind == "quit":
                break
            self._run_job(browser, kind, rest)

        self.state.gestures.stop()
        self.state.hand_play.stop()
        self.music.stop()
        self.notifications.stop()
        self.context.stop()
        self.window_watch.stop()
        self.session_watch.stop()
        self.dev_watch.stop()
        self.weather_watch.stop()
        self.proactive_vision.stop()
        browser.close()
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
        the listen that hears what they're saying."""
        self.bus.publish("user_interrupted", source=source)
        # Mid-conversation the follow-up listen is about to open anyway; a
        # queued tap on top would add a second, stray listen afterwards.
        if source == "voice" and not getattr(self, "_in_conversation", False):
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

    def _run_job(self, browser: LazyBrowser, kind: str, rest: list) -> None:
        # An interrupt silences only the turn it cut off.
        tts.clear_interrupt()
        trace = self.orchestrator.trace
        trace.begin(kind)
        try:
            if kind == "tap":
                self._listen_and_respond(browser)
            elif kind == "tick":
                self._browser_tick(browser)
            elif kind == "command":
                if rest[1:] == ["typed"]:
                    with _TYPED_LOCK:
                        self._typed_waiting = max(0, getattr(self, "_typed_waiting", 0) - 1)
                self._run_command(browser, rest[0])
            elif kind == "answer":
                self._listen_for_answer(browser)
            elif kind == "answer_question":
                self._listen_for_question(browser, *rest)
        except BrowserUnavailable as exc:  # only this job needed the browser; say so, keep going
            trace.failed(exc)
            print(f"Nikki: couldn't start the browser ({exc})", flush=True)
            self.orchestrator.say("Sorry, I couldn't open the browser for that one.")
        except Exception as exc:  # one bad job must not kill the worker thread
            trace.failed(exc)
            print(f"Nikki: that one didn't work ({type(exc).__name__}: {exc})", flush=True)
            bus = getattr(self, "bus", None)
            if bus is not None:  # don't leave her stuck "thinking" after a failed job
                bus.publish("state_changed", status="idle")
        finally:
            trace.end()
            tts.clear_interrupt()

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
        # Nikki Performance Controller: a re-greeting is one happy
        # performance (voice + hop), not flat delivery.
        self.orchestrator.trace.expect_reason(f"Welcome back, {name}.", f"I welcomed you back because face recognition verified {name}.", "auth")
        self.orchestrator.perform(f"Welcome back, {name}.", "happy")
        return True

    def _listen_and_respond(self, browser: Browser) -> None:
        _unmute_for_user(self.state)
        if not stt.ready():
            # The very first run downloads the speech model; a tap meanwhile
            # gets an answer rather than a mic that never opens.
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
                reverified = True  # _reverify already said "Welcome back, {name}." -- skip the second greeting below, one spoken line is enough
            except Exception:
                # never leave the pet stuck in the "thinking" state if the
                # re-auth path throws -- restore idle and let the worker's
                # job guard log the failure.
                self.bus.publish("state_changed", status="idle")
                raise

        # The greeting is a silent happy hop, not a spoken line: speaking it
        # kept the mic closed for the whole line, and opening the mic during
        # it would transcribe Nikki's own voice as the user's.
        if not reverified and self._should_greet():
            if self.state.affection.nickname():
                self.state.relationship_memory.mark("first_nickname")
            self.bus.publish("greeted")

        # From here until idle, a question she asks is answered inside this
        # conversation, not by a separate answer-listen (_on_thread_opened).
        self._in_conversation = True
        try:
            if self._typed_pending():
                return  # they typed instead; that line runs next
            spoken = self._listen_once(timeout=_TAP_LISTEN_S)
            if not spoken and stt.last_status == "silence":
                # A tap means "I want to say something": one gentle nudge
                # and a second chance before giving up, and then quietly.
                self.orchestrator.trace.expect_reason(_STILL_LISTENING_LINE, "I said that because you tapped me but hadn't started talking yet.", "tap")
                self.orchestrator.say(_STILL_LISTENING_LINE)
                spoken = self._listen_once(timeout=_TAP_RETRY_S)
                if not spoken and stt.last_status == "silence":
                    return
            self.bus.publish("state_changed", status="thinking")
            if not spoken:
                if (line := _NOTHING_HEARD_LINES.get(stt.last_status)) is not None:
                    self.orchestrator.trace.expect_reason(line, "I said that because you tapped me to talk and I didn't catch clear speech.", "tap")
                    self.orchestrator.say(line)
                return
            self._converse(spoken, browser)
        finally:
            self._in_conversation = False
            self.bus.publish("state_changed", status="idle")

    def _converse(self, spoken: str, browser: Browser) -> None:
        """Answer, then keep the conversation going (follow_up.py): the mic
        stays open for the next sentence -- especially whenever she asks a question --
        so one tap carries a natural back-and-forth. Silence ends it quietly."""
        self._question_pending = False
        self._respond(spoken, browser)
        for _ in range(follow_up.MAX_FOLLOW_UPS):
            is_question = getattr(self, "_question_pending", False)
            if not is_question and (not getattr(self, "conversation_mode", False) or follow_up.ends_conversation(spoken)):
                return
            if self.state.muted or self._typed_pending():
                return
            wait_s = follow_up.QUESTION_ANSWER_WAIT_S if is_question else follow_up.FOLLOW_UP_WAIT_S
            self._question_pending = False
            spoken = self._listen_once(timeout=wait_s)
            self.bus.publish("state_changed", status="thinking")
            if not spoken:
                return
            if follow_up.is_quiet_closer(spoken):
                self.orchestrator.trace.expect_reason("Okay.", "I said okay because you wrapped up the conversation.", "tap")
                self.orchestrator.say("Okay.")
                return
            self._respond(spoken, browser)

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
        arbiter = getattr(self.state, "speech_arbiter", None)
        if arbiter is not None and getattr(arbiter, "is_meeting_active", None) and arbiter.is_meeting_active():
            return
        self._question_pending = True
        if not getattr(self, "_in_conversation", False) and not getattr(self, "_listening", False):
            self._jobs.put(("answer_question", text))

    def _listen_for_question(self, browser: Browser, asked_text: str = "") -> None:
        """Hands-free listening job triggered whenever Nikki asks the user any question.
        Waits until her question finishes playing, then opens the microphone
        for their answer."""
        if self.state.muted or self._typed_pending() or self._needs_reauth():
            self._question_pending = False
            return
        self._in_conversation = True
        listened = False
        self._question_pending = False
        try:
            if not self._wait_until_question_asked():
                return
            if self._typed_pending():
                return
            listened = True
            self.bus.publish("state_changed", status="listening")
            spoken = self._listen_once(timeout=follow_up.QUESTION_ANSWER_WAIT_S)
            self.bus.publish("state_changed", status="thinking")
            if not spoken:
                return
            if follow_up.is_quiet_closer(spoken):
                self.orchestrator.say("Okay.")
                return
            self._converse(spoken, browser)
        finally:
            self._in_conversation = False
            if listened:
                self.bus.publish("state_changed", status="idle")

    def _listen_for_answer(self, browser: Browser) -> None:
        """The "answer" job: once she has finished asking, listen for the
        reply. Silence closes it quietly -- the question stays open for a
        later tap until it expires. Never for an unverified user (face
        gate), and not if the question was already answered."""
        if (self.state.muted or self._in_conversation or self._needs_reauth()):
            return
        self._in_conversation = True
        listened = False
        try:
            if not self._wait_until_question_asked():
                return
            store = getattr(self.state, "threads", None)
            if store is None or store.active() is None:
                return  # answered by a tap, or expired, while she was asking
            if self._typed_pending():
                return  # they're typing the answer
            listened = True
            spoken = self._listen_once(timeout=follow_up.FOLLOW_UP_WAIT_S)
            self.bus.publish("state_changed", status="thinking")
            if not spoken:
                return
            if follow_up.is_quiet_closer(spoken):
                self.orchestrator.trace.expect_reason("Okay.", "I said okay because you wrapped up the conversation.", "tap")
                self.orchestrator.say("Okay.")
                return
            self._converse(spoken, browser)
        finally:
            self._in_conversation = False
            if listened:
                self.bus.publish("state_changed", status="idle")

    def _wait_until_question_asked(self) -> bool:
        """Blocks until her question has been spoken, so the mic never
        hears her own voice. The question is usually still being spoken (or
        about to be) when this job starts. False if speech never finishes
        within follow_up.QUESTION_SPEAK_MAX_S."""
        start_by = time.monotonic() + follow_up.QUESTION_START_WAIT_S
        while not (tts.is_busy() or tts.is_speaking()) and time.monotonic() < start_by:
            time.sleep(0.05)
        done_by = time.monotonic() + follow_up.QUESTION_SPEAK_MAX_S
        while tts.is_busy() or tts.is_speaking():
            if time.monotonic() >= done_by:
                return False
            time.sleep(0.1)
        time.sleep(follow_up.AFTER_QUESTION_PAUSE_S)
        return True

    def _listen_once(self, timeout: float) -> str | None:
        self._listening = True
        self.bus.publish("state_changed", status="listening")
        self.level_meter.start()
        # Talked over her a moment ago? Then this listen starts with what
        # was said while she was still speaking (voice_interrupt handoff).
        handoff = voice_interrupt.claim_handoff()
        try:
            if handoff is not None:
                spoken = stt.listen(phrase_time_limit=_TAP_PHRASE_S, timeout=timeout, source=handoff)
            else:
                spoken = stt.listen(phrase_time_limit=_TAP_PHRASE_S, timeout=timeout)
        finally:
            self._listening = False
            self.level_meter.stop()
        self.orchestrator.trace.heard(spoken, stt.last_status)
        return spoken

    def _respond(self, spoken: str, browser: Browser) -> None:
        handle(spoken, browser, self.state)
        self._last_exchange_at = time.monotonic()
        # A finished listen->respond cycle is the relationship's bread and
        # butter -- counts more than a bare tap.
        self.state.affection.record("conversation")
        self.state.relationship_memory.note_conversation()

    def _run_command(self, browser: Browser, phrase: str) -> None:
        """Menu-triggered command or typed chat input (see submit_command).
        If her response asks a question, automatically transition to listening
        for the user's answer hands-free!"""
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
        try:
            self._respond(phrase, browser)
            # If the command asked a question, seamlessly listen for their answer!
            if getattr(self, "_question_pending", False) and not self.state.muted and not self._typed_pending():
                self._question_pending = False
                if self._wait_until_question_asked() and not self._typed_pending():
                    self.bus.publish("state_changed", status="listening")
                    spoken = self._listen_once(timeout=follow_up.QUESTION_ANSWER_WAIT_S)
                    self.bus.publish("state_changed", status="thinking")
                    if spoken and not follow_up.is_quiet_closer(spoken):
                        self._converse(spoken, browser)
        finally:
            self._in_conversation = False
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
        if digests is None or notes is None or goals is None or agenda is None:
            return
        summary = insights_module.weekly(digests, notes, goals, now, getattr(state, "learning", None))
        text = insights_module.describe_weekly(summary)
        question = None
        if any(h == "week" for _t, h, _p in summary["goals"]):
            text += " Do you want to keep, change or drop this week's goals?"
            question = (threads.AI_QUESTION, {"source": "weekly_review"})
        agenda.propose("weekly_review", text, 0.6, 6 * 3600.0, thread=question)
        insights_module.mark_weekly(now)

    def _lightweight_tick(self) -> None:
        """The part of the 60 s tick that needs no browser, so it runs off the
        worker thread (see submit_tick). It must never speak directly: it can
        now fire mid-conversation, so lines go through the agenda, which
        waits for a lull."""
        # Phase 0: every 60s tick is announced on the bus so later
        # phases (e.g. the Needs vector) can hook the same timer instead of
        # adding a second one. "ignored" fires when the affection decay
        # actually applies (pet has been ignored past the grace period) so
        # needs can push Stress up on the same schedule.
        self.bus.publish("background_tick")
        before = self.state.affection.last_seen
        self.state.affection.decay_if_ignored()
        if self.state.affection.last_seen != before:
            self.bus.publish("ignored")
        for what in self.state.reminders.due():
            reminders.propose(self.state, what)
        # EMO-style focus/DND mode: an auto-expiring mute (state.focus_until
        # is None unless a "focus mode for X minutes" command set it) --
        # checked on the same tick reminders already use, no second timer.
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
        # Phase 4: battery stays on the worker's 60s tick, but the low-state
        # republish now lives in the aggregated DesktopContext (which wraps
        # the unchanged BatteryMonitor).
        self.context.poll_battery()
        # Phase 5: promote any repeated (event, hour, day) routines into
        # habits and announce the ones whose hour is now.
        self.state.memory.analyze()
        # Character 2.0 Phase 6: retention -- prune stale/old semantic facts
        # and episodic events on the same "slow loop: memory maintenance"
        # cadence the plan calls for (no new timer).
        self.state.semantic_memory.prune_stale()
        self.state.episodic_memory.prune_old()
        self.state.journal.prune_old()
        if activity_insights_enabled():
            self.state.digests.refresh(self.state.journal)
            situation_module.refresh(self.state)
        # P6.5: count yesterday's plan slips; ask what to do with a task that
        # has slipped three days running.
        for slipped in day_plan_module.rollover(self.state):
            self.state.agenda.propose(
                "task_strike", day_plan_module.strike_question(slipped), 0.5, 4 * 3600.0,
                thread=(threads.TASK_STRIKE, {"task": slipped.id}),
            )
        self._propose_weekly_review()
        suggestions_module.run_tick(self.state)
        # Phase 7: cross the daily routine bucket if the hour changed --
        # publishes routine_transition exactly once per boundary (see
        # RoutineScheduler.check), which Bubble speaks a wake/sleep quip for.
        self.state.routine.check()
        # Daily-help: once-per-day briefing/recap, gated on the current
        # bucket + a persisted date rather than routine's transition event
        # (see DailyAnnouncer's docstring for why).
        self.state.daily_announcer.check()
        # EMO-style: the laptop itself (not just this app) has been on a
        # long time -- fires "long_session" at most once per boot.
        self.state.uptime_watcher.check()

    def _browser_tick(self, browser: Browser) -> None:
        """The part of the tick that touches Playwright, which is bound to the
        worker thread -- so it stays a queued job."""
        # Phase 9: if a scheduled meeting just started, publish it so the
        # reaction table can switch the pet into quiet mode.
        self._track_meeting(check_and_join_due(browser))
        # Long-listening comment: counts real song changes on the tracked
        # YouTube Music tab (see web_actions.poll_song_change) instead of a
        # flat timer, so Nikki only speaks up after a real multi-song
        # session rather than every couple of minutes.
        if self.context.music_playing:
            if web_actions.poll_song_change(browser):
                self.bus.publish("long_listening")
        else:
            web_actions.reset_music_session()


class Bubble(DragMixin, WanderMixin, PerchMixin, AnimationMixin, SpeechMixin, ReactionsMixin, EmotionMixin, AgendaMixin, MenuMixin, HandPlayMixin, Avatar3DMixin, DirectorMixin, QWidget):
    # Emitted from the talk hotkey's own thread (talk_hotkey.py); Qt queues
    # it onto the UI thread, where _on_talk_hotkey runs.
    talk_hotkey_pressed = Signal()
    quit_requested_signal = Signal()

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
        keyboard focus, so a hotkey press never pulls you out of your app."""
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
        hwnd = int(self.winId())
        if not win32_windows.covered_by_other_program(hwnd):
            return
        win32_windows.raise_topmost(hwnd)
        if self._avatar_3d is not None and self._avatar_3d.isVisible():
            win32_windows.raise_topmost(int(self._avatar_3d.winId()))
        # Her own windows (speech bubble, chat bar) go back above her.
        for widget in QApplication.topLevelWidgets():
            if widget is not self and widget.isVisible() and widget.windowFlags() & Qt.WindowStaysOnTopHint:
                widget.raise_()

    def showEvent(self, event) -> None:  # noqa: N802 (Qt override)
        super().showEvent(event)
        if sys.platform == "win32":
            win32_windows.raise_topmost(int(self.winId()))
        self.bring_to_top()
        if self._avatar_3d is not None:
            # 3D view is a separate top-level window; sync its screen position
            # and ensure it's visible now that we are.
            self._avatar_3d.sync_to_companion()
            self._avatar_3d.show()
            # If QML already finished loading before we were shown, fire ready now
            # so the greeting never hangs waiting for a signal that already fired.
            from PySide6.QtQuickWidgets import QQuickWidget
            if self._avatar_3d.status() == QQuickWidget.Ready and not getattr(self._avatar_3d, "_ready_signaled", False):
                self._on_avatar_3d_ready()
        else:
            if hasattr(self.worker, "notify_ui_ready"):
                self.worker.notify_ui_ready()

    def _on_avatar_3d_ready(self) -> None:
        """Called as soon as the 3D viewport renders and swaps its first frame."""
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

    def __init__(self, worker: BrowserWorker) -> None:
        super().__init__()
        self.worker = worker
        self.status = "idle"
        # Phase 2: the immutable birth chart (state.personality) multiplies
        # the behavior knobs below -- sit chance, wander pause, mid-walk
        # reversal, drag-annoy threshold, and cursor-follow frequency.
        self._personality = worker.state.personality
        # Phase 3: the startup mood draws from a context-assembled weight
        # table (hour + needs + recent sensor events) instead of hour alone
        # -- her first baseline in the emotion engine.
        self._set_baseline_mood(
            mood_weighting.wake_mood(
                datetime.now().hour,
                self.worker.state.needs,
                self.worker.state.recent_events.active(),
                extra_bias=self.worker.state.emotional_events.bias_weights(),
            ),
            "startup",
        )
        # The emotion pipeline's avatar half (ui_emotion.py): gestures a
        # fresh feeling earns, never the same flourish twice in a row.
        self._last_gesture_at: dict[str, float] = {}
        # Checking on you while you're idle, with backoff (ui_emotion.py).
        self._idle_since = 0.0
        self._last_check_at = 0.0
        self._unanswered_checks = 0
        # Waving the cursor around her is an invitation to play.
        self._cursor_play = CursorPlayDetector()
        self._napped_at_press = False  # a tap that woke her from a nap stretches
        # Set by _poll_speech while a line's audio is actually playing:
        # the body and mouth follow the voice.
        self._voice_live = False
        self._mouth_open = False
        self._mouth_level = 0.0
        self._phase = 0.0
        self.quit_requested_signal.connect(self._quit_with_farewell, Qt.QueuedConnection)
        worker.bus.subscribe("state_changed", self._apply_status)
        worker.bus.subscribe("user_said", lambda text="": self._show_user_speech(text))
        # Phase 2a: refresh the tray tooltip's needs summary on the 60s tick.
        worker.bus.subscribe("background_tick", self._refresh_tray_tooltip)
        # Character 2.0 Phase 3: re-evaluate the current autonomous goal on
        # the same tick (see nikki/daily_life.py) -- reuses the existing 60s
        # cadence rather than a new timer.
        worker.bus.subscribe("background_tick", self._on_daily_life_tick)
        # Phase 4: react to the aggregated context events (a toast arrived,
        # the focused app changed) instead of polling each sensor itself.
        worker.bus.subscribe("app_focused", self._on_app_focused)
        # "follow me", "stay here", "sit on my window", "get down" (voice commands).
        worker.bus.subscribe("companion_request", self._on_companion_request)
        # Phase 5: a learned routine recurred -- say its line.
        worker.bus.subscribe("habit_detected", self._on_habit_detected)
        # Character 2.0 Phase 5: a relationship milestone was reached for
        # the first time ever.
        worker.bus.subscribe("milestone_reached", self._on_milestone_reached)
        # Phase 7: the daily routine bucket changed (wake/lunch/evening/night)
        # -- say a one-line quip, idle-gated like the other reactions.
        worker.bus.subscribe("routine_transition", self._on_routine_transition)
        # Daily-help: a continuous session ran past the configured interval
        # -- suggest a break, idle-gated like the other spoken reactions.
        worker.bus.subscribe("break_suggested", self._on_break_suggested)
        worker.bus.subscribe("proactive_vision_insight", self._on_vision_insight)
        worker.bus.subscribe("morning_briefing_due", self._on_morning_briefing_due)
        worker.bus.subscribe("evening_recap_due", self._on_evening_recap_due)
        # Hide and seek: the pet actually disappears/reappears (see
        # commands.py's _play_hide_and_seek and ui_reactions.py's handlers),
        # not idle-gated -- the game only ever starts from a direct command.
        worker.bus.subscribe("hide_and_seek_start", self._on_hide_and_seek_start)
        worker.bus.subscribe("hide_and_seek_end", self._on_hide_and_seek_end)
        # EMO-style guard mode: fires on the same presence edge as the
        # ordinary greeting, but never idle-gated -- the whole point is to
        # notice someone even mid-conversation or mid-wander.
        worker.bus.subscribe("guard_alert", self._on_guard_alert)
        # Character 2.0 Phase 12 gap-fill: second subscribers alongside the
        # declarative reaction table below (reactions.py already handles
        # "praise"'s mood bias / emotion_rules.py and "chase_caught"'s
        # GOTCHA_LINES + jump bounce) -- these only add the sprite
        # flourish (thank_you / an occasional tease wink), never replace
        # the table-driven response.
        worker.bus.subscribe("greeted", self._on_greeted)
        worker.bus.subscribe("praise", self._on_praise)
        worker.bus.subscribe("chase_caught", self._on_chase_caught)
        worker.bus.subscribe("teased", self._on_teased)
        # EMO-style: the laptop's been on a long time -- deliberately NOT
        # idle-gated (see _on_long_session), unlike the other reactions.
        worker.bus.subscribe("long_session", self._on_long_session)
        # OS session awareness (session_watch.py): lock/unlock, waking from
        # sleep, and input-idle time. Custom handlers (not the declarative
        # reaction table) since they drive stateful animation, not just a
        # one-shot line -- both funnel into the "welcomed_back" reaction
        # below for the actual greet.
        worker.bus.subscribe("session_locked", self._on_session_locked)
        worker.bus.subscribe("session_woke", self._on_session_woke)
        worker.bus.subscribe("idle_state", self._on_idle_state)
        # Weather-driven visuals: the umbrella/sunglasses overlay tracks
        # this directly (see _paint_accessories); the one-shot ambient
        # comment (weather_rain/weather_snow/weather_sunny) goes through
        # the declarative reaction table below like everything else.
        worker.bus.subscribe("weather_state", self._on_weather_state)
        # An LLM-sourced reply (commands.py's _stream_ai_reply, which
        # publishes it before the first sentence) tags its own emotion --
        # nudge mood the same way periodic drift does (see ui_reactions.py's
        # _on_llm_emotion).
        worker.bus.subscribe("llm_emotion", self._on_llm_emotion)
        # Every emotion-engine update (BrowserWorker republishes it): the
        # gesture it earns, the apology when a teasing sulk resolves.
        self._wire_emotion(worker.bus)
        # Phase 9: every reaction event routes through the one declarative
        # table dispatcher (nikki/reactions.py). The notification event used
        # to have its own handler; proximity/music/presence used to be
        # handled inline in per-tick checks -- all of that is one table now.
        for _event in reactions.REACTIONS:
            worker.bus.subscribe(_event, lambda _e=_event, **payload: self._dispatch_reaction(_e, **payload))
        self._drag_offset: QPoint | None = None
        self._press_pos: QPoint | None = None
        # Dropped outside the toolbar band it's allowed to walk on (e.g. the
        # middle of the screen) -- gravity takes over and it drops straight
        # back down to the band instead of just staying wherever it landed.
        self._falling = False
        self._fall_vel = 0.0
        self._fall_target_y = 0
        # Cursor-relational play: holding the mouse down without dragging
        # (rather than a quick tap-click or an actual drag) reads as
        # petting. One-shot timer armed on press, cancelled on real
        # movement or release; _petted_this_press suppresses the normal
        # tap-click handling once it's fired so a pet doesn't also count as
        # a click/listen trigger.
        self._pet_timer = QTimer(self)
        self._pet_timer.setSingleShot(True)
        self._pet_timer.timeout.connect(self._on_pet_hold)
        self._petted_this_press = False

        self._facing = 1  # 1 = right, -1 = left; flips which way the eyes/sprite face
        self._wander_target: QPoint | None = None
        self._is_wandering = False
        self._patrol_facing: int | None = None  # while on a side patrol, which edge it faces
        self._turning = False  # a mid-walk turn clip is playing; walking is paused
        self._walk_origin: QPoint | None = None  # where the current walk started
        self._reversed = False  # whether this walk already changed its mind and turned back
        self._reverse_roll: float | None = None  # once-per-walk dice roll for turning around
        self._following = False  # mid-session shadowing the cursor along the bottom strip
        self._follow_until = 0.0
        # Cursor-relational play: which behavior a "following" session is
        # actually running -- "follow" (shadow at a comfortable distance,
        # the original behavior), "chase" (faster, closer pursuit),
        # "run_away" (flee the cursor), or "sit_beside" (a chase/follow
        # that reached the cursor and stopped to settle next to it instead
        # of continuing to pursue). None outside a session.
        self._cursor_mode: str | None = None
        self._peeking_icons = False  # Phase 12: a wander aimed at the desktop-icon grid  # monotonic time when the current follow session ends
        # Window sitting/peeking: same shape as the icon-peek flag above,
        # but targeting the currently-focused window's top edge (via
        # worker.context.current_window_rect, opt-in NIKKI_APP_AWARENESS).
        # _pending_window_sit/_pending_window_peek mark a walk in progress
        # toward that target; _sitting_on_window is the settled state that
        # the window-follow timer (_reposition_on_window) keeps anchored to
        # the window as it moves.
        self._pending_window_sit = False
        self._pending_window_peek = False
        self._sitting_on_window = False
        # Quiet-sit mode: same shape as window-sitting above, but triggered
        # by worker.context.focus_mode (music actually playing, or a
        # recognized video site in focus) instead of a wander dice roll.
        # _pending_quiet_sit marks a walk toward the spot in progress;
        # _sitting_quiet is the settled state, which ends only when
        # focus_mode leaves music/video (see _on_focus_mode_changed), not on
        # a timer. _focus_mode mirrors worker.context.focus_mode so edge
        # transitions (entering/leaving fullscreen, coding, etc.) can be
        # detected without re-deriving it every anim tick.
        self._pending_quiet_sit = False
        self._sitting_quiet = False
        self._quiet_sit_reason: str | None = None
        self._focus_mode = "normal"
        self._focus_mode_since = time.monotonic()  # when _focus_mode last changed (SUPPORT_FOCUS)
        # User-toggleable via the right-click menu (both default on) --
        # cursor-relational play and window-sitting are the two new
        # behaviors intrusive enough that some users will want them off.
        self._cursor_follow_enabled = True
        self._window_sit_enabled = True
        self._os_idle_napping = False  # True while napping from OS-level input idle (see _on_idle_state)
        # Character 2.0 Phase 3 gap-fill: EXPLORE/OBSERVE nudge the very next
        # _begin_walk_to_new_target call toward curiosity-flavored targets
        # (monitor jump/icon peek for EXPLORE, window peek/sit for OBSERVE)
        # instead of changing nothing. Consumed and cleared on that one call.
        self._pending_goal_bias: str | None = None
        self._weather_condition: str | None = None  # "rain"/"snow"/"sunny"/None -- drives the umbrella/sunglasses overlay
        self._farewell_started = False  # guards _quit_with_farewell against firing twice
        self._bounce_start: float | None = None  # monotonic time of the last 'just answered' hop
        # Nikki Performance Controller: how strongly the current hop comes
        # through (0-1, set from the line's intensity; plain clicks/pets
        # stay at full strength 1.0). Read by _bounce_offset.
        self._bounce_intensity = 1.0
        self._dancing_until = 0.0  # monotonic time the current music-dance runs until
        self._dying_until = 0.0  # monotonic time the Quick Draw "playing dead" flourish runs until
        self._celebrating_until = 0.0  # monotonic time the game_win confetti overlay runs until
        self._last_app_reaction = 0.0  # cooldown for focused-app quips (Phase 4)
        self._app_seen_at: dict[str, float] = {}  # app -> when last focused (novelty gate)
        self._last_teased_at = 0.0  # Phase 12 gap-fill: monotonic time "teased" last fired, for the apology gesture
        # Phase 9: one cooldown ledger for every table-driven reaction event
        # (proximity/music/presence/notification/drag/teased/click/double_click/
        # meeting_started). The old per-reaction fields live here now.
        self._last_reaction: dict[str, float] = {}
        # A second, global gate on top of each reaction's own cooldown above
        # -- several different UNRELATED ambient events could each be
        # individually "off cooldown" within the same minute and end up
        # queued back-to-back with no pause between them. _say_ambient
        # enforces AMBIENT_SPEECH_GAP_S between ANY two ambient remarks,
        # regardless of which event triggered them.
        self._last_ambient_speech_at = 0.0
        self._last_quip_text: str | None = None  # avoid repeating the same idle line twice in a row
        self._presence: presence.PresenceMonitor | None = None  # opt-in ambient scan
        self._presence_was_present = False  # last known room-occupied state
        self._blinking = False

        # Sprite animation. Falls back to the old drawn circle-face if the
        # sprite assets aren't present (e.g. a fresh checkout that hasn't
        # run the slicing step) rather than crashing.
        self._use_sprites = sprites.AVAILABLE
        self._action = "idle"
        self._action_frames = sprites.IDLE if self._use_sprites else []
        self._frame_index = 0
        self._frame_elapsed_ms = 0.0
        self._on_action_done: "Callable[[], None] | None" = None
        self._sitting = False  # settled into the SIT pose during a wander pause
        self._stand_up_at = 0.0  # when the current sit ends (ui_wander.py's _settle_sitting)
        self._stood_up_at = float("-inf")  # when she last got up -- she doesn't sit again right away
        self._forced_action: str | None = None  # menu-picked "hold this pose" (sit/dance/sleep/bow)
        self._muted_by_pose = False  # True while a forced Sit/Sleep pose is the reason muted=True (see _start_forced_pose)
        self._forced_until = 0.0  # monotonic time the current forced pose runs until
        self._init_hand_play()
        # The one engine behind everything her body does (director.py via
        # ui_director.py): her mode, and the gate every flourish asks.
        self._init_director()
        worker.bus.subscribe("behavior_mode", self._refresh_tray_tooltip)

        # Speech bubble, driven by polling tts's performance timeline
        # (Character 2.0 speech-sync work): progressively revealed in step
        # with actual audio playback, not shown all at once.
        self._speech = SpeechBubble()
        self._chat_bar = QuickChatBar(on_submit=self.worker.submit_typed)
        self._last_shown_speech: str | None = None
        self._performance_mood: str | None = None
        # Character 2.0 Phase 14: an always-visible, live-updating debug HUD
        # replacing Phase 0's "reopen the menu to refresh" QMessageBox --
        # only exists at all when NIKKI_DEBUG is on, same gate the old menu
        # entry used, so a normal run pays nothing for it.
        self._debug_hud = DebugHUD() if debug_log.ENABLED else None
        # Help window (MenuMixin._show_help): lazy singleton, created on
        # first open rather than eagerly like the two above -- it's a
        # static reference list, so there's nothing to lose by deferring
        # construction until someone actually asks for it.
        self._help_dialog = None
        self._day_view_dialog = None
        worker.bus.subscribe("open_day_view", lambda **_k: self._show_day_view())
        worker.bus.subscribe("open_dashboard", lambda **_k: self._show_dashboard())
        worker.bus.subscribe("notes_updated", self._refresh_day_view)
        # Interview Dashboard: a normal (non-frameless) window, built once
        # and reused every session -- auto-opened on interview_started,
        # left open afterward so the closing summary stays readable. The
        # "Keep Answering" button sets state.interview_extend_event, which
        # run_interview's extend_check_fn (worker thread) polls -- the
        # GUI->worker half of the interview UI's cross-thread wiring; the
        # worker->GUI half is the interview_* bus events subscribed below.
        from nikki.interaction import tts as _tts, stt as _stt

        self._interview_dashboard = InterviewDashboard()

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

        self._interview_dashboard.set_extend_requested_callback(_on_extend)
        self._interview_dashboard.set_done_requested_callback(_on_done)
        self._interview_dashboard.set_repeat_requested_callback(_on_repeat)
        self._interview_dashboard.set_stop_requested_callback(_on_stop)

        def _on_interview_started(config, recall_hint, total):
            self._interview_dashboard.on_interview_started(config, recall_hint, total)
            self.bring_to_top()
            if self._avatar_3d is not None:
                self._avatar_3d.raise_()

        def _on_interview_listening(**kwargs):
            self._interview_dashboard.on_interview_listening(**kwargs)
            self._apply_status("listening")

        def _on_interview_thinking(**kwargs):
            self._interview_dashboard.on_interview_thinking(**kwargs)
            self._apply_status("thinking")

        def _on_interview_ended(**kwargs):
            self._interview_dashboard.on_interview_ended(**kwargs)
            self._apply_status("idle")

        def _on_interview_cancelled(**kwargs):
            self._interview_dashboard.on_interview_cancelled(**kwargs)
            self._apply_status("idle")

        worker.bus.subscribe("interview_started", _on_interview_started)
        worker.bus.subscribe("interview_question", self._interview_dashboard.on_interview_question)
        worker.bus.subscribe("interview_listening", _on_interview_listening)
        worker.bus.subscribe("interview_awaiting_extension", self._interview_dashboard.on_interview_awaiting_extension)
        worker.bus.subscribe("interview_answer", self._interview_dashboard.on_interview_answer)
        worker.bus.subscribe("interview_thinking", _on_interview_thinking)
        worker.bus.subscribe("interview_feedback", self._interview_dashboard.on_interview_feedback)
        worker.bus.subscribe("interview_ended", _on_interview_ended)
        worker.bus.subscribe("interview_cancelled", _on_interview_cancelled)
        self._active_performance = None  # the tts.NikkiPerformance currently being revealed, or None
        # Nikki Performance Controller: the emotion of the line currently
        # being spoken (or None) -- set by ui_speech.py's _poll_speech from
        # the shared timeline, read by ui_animation.py's fallback face so
        # the face matches the line while it's live (see _paint_face).
        self._speech_hide_timer = QTimer(self)
        self._speech_hide_timer.setSingleShot(True)
        self._speech_hide_timer.timeout.connect(self._speech.hide)

        # Reactions to being picked up (drag-window tracking; the *lines*
        # come from the reaction table now).
        self._drag_times: list[float] = []
        self._annoyed_shown = False
        self._last_tap_time = 0.0  # Phase 9: double-click detection

        self.setWindowTitle("Nikki Desktop Companion")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        # User-customizable size (right-click menu, persisted): the widget
        # itself is resized, not just what's drawn -- every other size-aware
        # calculation (wander bounds, edge zones, window-sit clamping...)
        # already reads self.width()/height() dynamically, so a bigger/
        # smaller pet just falls out of that math for free. Also puts on the
        # 3D model when that's her look (ui_avatar_3d.py), which sizes her.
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

        # Character timers: each reschedules itself with a fresh random delay
        # every time it fires, rather than running on a fixed period.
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

        # Silent sub-minute "aliveness" between quips/wanders: a quick
        # wordless glance, look around, hop or stretch. Polled every second;
        # the Behavior Director decides when one is due and which.
        self._fidget_timer = QTimer(self)
        self._fidget_timer.timeout.connect(self._maybe_fidget)
        self._fidget_timer.start(1_000)

        # Phase 4: the context poll cadence (the "one poll interval" the
        # manual test refers to) -- DesktopContext republishes sensor state
        # changes as bus events on this tick.
        self._context_timer = QTimer(self)
        self._context_timer.timeout.connect(self.worker.context.poll)
        self._context_timer.start(3_000)

        # Window sitting: light re-anchor tick, only does anything while
        # _sitting_on_window is True (see _reposition_on_window) -- cheap
        # cached-property reads the rest of the time.
        self._window_follow_timer = QTimer(self)
        self._window_follow_timer.timeout.connect(self._reposition_on_window)
        self._window_follow_timer.start(1_000)

        # M5: the 5-dot eye calibration overlay, driven by gesture control.
        self._gaze_overlay = GazeCalibrationOverlay()
        worker.bus.subscribe("gaze_calibration_target", self._gaze_overlay.show_target)
        worker.bus.subscribe("gaze_calibration_done", self._on_gaze_calibration_done)
        worker.bus.subscribe("accessibility_changed", self._sync_accessibility_ui)
        worker.bus.subscribe("open_accessibility_wizard", lambda **_k: self._show_accessibility_wizard())
        worker.bus.subscribe("open_model_downloader", lambda **_k: self._show_model_downloader())
        self._sync_accessibility_ui()

        # M8: first start -- offer the setup form once the pet is on screen.
        if ui_setup.needs_setup():
            QTimer.singleShot(2500, self._show_setup)

        # M2: the agenda's beat loop -- everything Nikki says unprompted,
        # beyond in-the-moment reactions, goes through it (ui_agenda.py).
        self._init_agenda()

        if presence.enabled():
            # Opt-in ambient presence scan (face-detection only, nothing
            # stored). While gesture control is running, the detector
            # opportunistically borrows its already-open camera's latest
            # frame instead of opening a second one (see presence.py's
            # _detect_face_once) -- so skip_if only needs to guard against
            # a camera-based game (vision_games.py), which has genuinely
            # exclusive use of the device for its turn.
            self._presence = presence.PresenceMonitor(
                # Hand play holds the camera the same way gesture control
                # does (the two never run together), and exposes the same
                # running/latest_frame() pair -- borrow from whichever is on.
                detector=lambda: presence._detect_face_once(
                    gestures=self.worker.state.hand_play if self.worker.state.hand_play.running else self.worker.state.gestures
                ),
                skip_if=lambda: vision_games.camera_busy,
            )
            self._presence.start()
            self.worker.context.attach_presence(self._presence)

        # Above every window, all the time (see _keep_on_top).
        self._top_timer = QTimer(self)
        self._top_timer.timeout.connect(self._keep_on_top)
        self._top_timer.start(_TOP_CHECK_MS)


    def _on_gaze_calibration_done(self, ok: bool = False, reason: str | None = None, **_ignored) -> None:
        """M5: hide the dots and say how it went -- a direct reply to the
        user's "calibrate my eyes", so spoken now, not via the agenda."""
        self._gaze_overlay.finish()
        threading.Thread(target=tts.say, args=(_gaze_calibration_line(ok, reason),), daemon=True).start()

    def set_avatar_visible(self, visible: bool) -> None:
        """Toggle desktop avatar (Bubble + 3D view) visibility cleanly."""
        self.setVisible(visible)

    def setVisible(self, visible: bool) -> None:  # noqa: N802 (Qt override)
        super().setVisible(visible)
        if hasattr(self, "_avatar_3d_view") and self._avatar_3d_view is not None:
            if visible and getattr(self.worker.state.appearance, "avatar_mode", "3d") == "3d":
                self._avatar_3d = self._avatar_3d_view
                self._avatar_3d.sync_to_companion()
                self._avatar_3d.show()
                self._avatar_3d.raise_()
            else:
                self._avatar_3d_view.hide()
        if not visible and hasattr(self, "_wander_timer"):
            self._wander_timer.stop()
        elif visible and hasattr(self, "_wander_timer"):
            self._pause_before_wandering()

    def open_app_window(self) -> None:
        from nikki.ui.ui_app_window import NikkiAppWindow
        win = NikkiAppWindow.get_instance(bubble=self, worker=self.worker)
        win.show()
        win.raise_()
        win.activateWindow()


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


def run() -> None:
    os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.window=false")
    try:
        from PySide6.QtGui import QSurfaceFormat
        _fmt = QSurfaceFormat()
        _fmt.setAlphaBufferSize(8)
        _fmt.setDepthBufferSize(24)
        _fmt.setStencilBufferSize(8)
        from nikki.core import resources
        _fmt.setSamples(resources.pick(low=0, balanced=4))  # no MSAA on a low-memory machine
        _fmt.setSwapInterval(1)
        QSurfaceFormat.setDefaultFormat(_fmt)
    except Exception:
        pass
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)

    bus = EventBus()
    worker = BrowserWorker(bus)
    sprites.set_skin(worker.state.appearance.skin_name)

    print("Nikki: Initializing companion window & 3D avatar viewport...", flush=True)
    bubble = Bubble(worker)
    print(f"Nikki: Showing companion window at desktop coordinates ({bubble.x()}, {bubble.y()}) [size {bubble.width()}x{bubble.height()}]...", flush=True)
    bubble.show()
    bubble.bring_to_top()
    bubble.raise_()
    bubble.activateWindow()

    # First-launch Windows OS permissions prompt (asks for window control, browser tabs, personal info)
    from nikki.ui.ui_permissions_dialog import prompt_permissions_if_needed
    QTimer.singleShot(600, lambda: prompt_permissions_if_needed(parent=bubble))

    # Launch into full App Control Hub if requested
    if "--app" in sys.argv or "--hub" in sys.argv or os.getenv("NIKKI_OPEN_APP", "").lower() in ("1", "true"):
        QTimer.singleShot(100, bubble.open_app_window)

    # Start the worker thread after the bubble window and 3D avatar are mounted and shown
    worker.start()
    print(f"Nikki: 3D avatar window visible at screen position ({bubble.x()}, {bubble.y()}) [size {bubble.width()}x{bubble.height()}]", flush=True)
    # Talk from any app (talk_hotkey.py): same as tapping her.
    bubble.talk_hotkey_pressed.connect(bubble._on_talk_hotkey)
    bubble._talk_hotkey = talk_hotkey.TalkHotkey(bubble.talk_hotkey_pressed.emit, talk_hotkey.spec_from_env())
    if bubble._talk_hotkey.start():
        print(f"Nikki: press {talk_hotkey.display(bubble._talk_hotkey.spec)} anywhere to talk", flush=True)
    elif bubble._talk_hotkey.spec:
        print(f"Nikki: talk hotkey not available ({bubble._talk_hotkey.status})", flush=True)
    # Routed through the bubble (not app.quit directly) so the voice "exit"
    # command gets the same wave-goodbye farewell as the tray/menu Quit
    # action, instead of the app vanishing mid-animation.
    bus.subscribe("quit_requested", bubble.request_quit)

    # Ctrl+C in the launching terminal: Python's default SIGINT handler just
    # raises KeyboardInterrupt wherever the interpreter happens to be when
    # the signal is next checked -- with Qt's event loop, that's an
    # arbitrary point mid-callback (whichever QTimer fires next, e.g.
    # _on_anim_tick), which prints an ugly traceback instead of exiting.
    # Route it through the same graceful farewell as every other quit path
    # instead of leaving the default handler in place.
    signal.signal(signal.SIGINT, lambda *_args: bubble.request_quit())

    worker.orchestrator.schedule.start()

    app.aboutToQuit.connect(worker.submit_quit)
    app.exec()
