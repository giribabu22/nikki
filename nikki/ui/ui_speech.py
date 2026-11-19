"""SpeechBubble widget + the Bubble speech/idle-remark behavior (quips,
fidgets, the floating text balloon) -- split out of ui.py verbatim."""
from __future__ import annotations

import random
import threading
import time
from datetime import datetime

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from nikki.ai import character_brain, dialogue_quality, goals, social_awareness
from nikki.avatar import performance, sprites
from nikki.companion import activities, jokes, session_watch
from nikki.core import debug_log, speech_arbiter
from nikki.interaction import tts
from nikki.avatar.animation_registry import ONE_SHOT_BODY_ACTIONS as _ONE_SHOT_BODY_ACTIONS
from nikki.avatar.animation_registry import ONE_SHOT_GESTURE_ACTIONS as _ONE_SHOT_GESTURE_ACTIONS
from nikki.core.config import AMBIENT_SPEECH_GAP_S
from nikki.ai.moods import QUIPS as _QUIPS

_SPEECH_DISPLAY_MIN_S = 2.0  # floor -- even "Hi!" needs a moment to be readable
_SPEECH_DISPLAY_MAX_S = 12.0  # ceiling -- a very long reply doesn't hold the bubble forever
_SPEECH_DISPLAY_PAD_S = 0.6  # a little extra beyond the raw speaking time so reading isn't a race
_SPEECH_MAX_WIDTH = 290
_SPEECH_PADDING = 12
_SPEECH_TAIL = 9  # the little point toward her, so the words come *from* her
_SPEECH_SHADOW = 4
_HEAD_TOP_3D = 0.09  # her hair's top, as a fraction of the 3D window's height (measured)

_QUIP_MS = (480_000, 1_200_000)  # 8-20 min between unprompted remarks
_QUIP_TYPING_RETRY_MS = 4_000  # a remark held while you type: try again this soon

# Occasional idle antics -- stretch/yawn/hum -- text + audio only, no new
# art needed. Mixed into the mood-quip pool at ~30% so the pet's idle
# chatter has physical little moments, not just commentary.
_IDLE_ANTICS = [
    "*stretches* Ahh, that's better.",
    "*yawn* ...okay, I'm awake.",
    "*hums a little tune*",
    "la la la~",
    "*cracks my knuckles* Ready when you are.",
]


def _speech_display_seconds(text: str) -> float:
    """How long to keep the speech bubble up: matched to how long tts.say()
    actually takes to speak `text` (tts._SPEECH_RATE words/minute) instead of
    a fixed 4s -- a one-word quip and a full sentence used to get the same
    on-screen time, so short lines lingered and long ones vanished mid-read."""
    words = max(1, len(text.split()))
    spoken_s = words / tts._SPEECH_RATE * 60
    return min(_SPEECH_DISPLAY_MAX_S, max(_SPEECH_DISPLAY_MIN_S, spoken_s + _SPEECH_DISPLAY_PAD_S))


class SpeechBubble(QWidget):
    """A floating text balloon shown above the pet whenever it speaks or
    when the user speaks -- showing both sides of the dialogue so the user
    has clear visual confirmation of what was heard, thought, and answered."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._text = ""
        self._speaker = "nikki"
        self._is_thinking = False
        self._is_listening = False
        self._font = QFont("Segoe UI", 9)
        self._font.setStyleStrategy(QFont.PreferAntialias)
        self._header_font = QFont("Segoe UI", 8)
        self._header_font.setBold(True)
        self._header_font.setStyleStrategy(QFont.PreferAntialias)
        self._max_width = _SPEECH_MAX_WIDTH
        self.hide()

    def set_large_target(self, on: bool) -> None:
        self._font.setPointSize(12 if on else 9)
        self._header_font.setPointSize(10 if on else 8)
        self._max_width = 380 if on else _SPEECH_MAX_WIDTH

    def show_text(
        self,
        text: str,
        anchor_global_x: int,
        anchor_global_y: int,
        speaker: str = "nikki",
        is_thinking: bool = False,
    ) -> None:
        self._text = text
        self._speaker = speaker
        self._is_thinking = is_thinking
        metrics = QFontMetrics(self._font)
        max_w = getattr(self, "_max_width", _SPEECH_MAX_WIDTH)
        bounds = metrics.boundingRect(0, 0, max_w, 1000, int(Qt.TextWordWrap), text)
        header_height = 16
        self.resize(
            max(90, bounds.width() + _SPEECH_PADDING * 2) + _SPEECH_SHADOW,
            bounds.height() + _SPEECH_PADDING * 2 + header_height + _SPEECH_TAIL + _SPEECH_SHADOW,
        )
        self.reposition(anchor_global_x, anchor_global_y)
        self.show()
        self.raise_()
        self.update()

    def show_thinking(self, anchor_global_x: int, anchor_global_y: int) -> None:
        """Visual conversational UX indicator when Nikki is actively reasoning."""
        self._is_listening = False
        self.show_text("Thinking · · ·", anchor_global_x, anchor_global_y, speaker="nikki", is_thinking=True)

    def show_listening(self, anchor_global_x: int, anchor_global_y: int) -> None:
        """Visual conversational UX indicator when Nikki is actively listening for the user's answer."""
        self._is_thinking = False
        self._is_listening = True
        self.show_text("Listening for your reply · · ·", anchor_global_x, anchor_global_y, speaker="listening")

    def reposition(self, anchor_global_x: int, anchor_global_y: int) -> None:
        # The tail's tip lands just above her head.
        self.move(anchor_global_x - self.width() // 2, anchor_global_y - self.height() + 4)

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt override)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        is_user = self._speaker == "user"
        is_thinking = getattr(self, "_is_thinking", False)

        from nikki.ui import theme
        is_dark = theme.system_is_dark()

        if is_user:
            bg_color = QColor(26, 32, 53, 248) if is_dark else QColor(245, 248, 255, 248)
            border_color = QColor(129, 140, 248, 220) if is_dark else QColor(99, 102, 241, 200)
            tag_color = QColor(165, 180, 252) if is_dark else QColor(79, 70, 229)
            dot_color = QColor(99, 102, 241)
            text_color = QColor(241, 245, 249) if is_dark else QColor(30, 41, 59)
            speaker_tag = "You"
        elif is_thinking:
            bg_color = QColor(36, 30, 18, 248) if is_dark else QColor(255, 253, 235, 248)
            border_color = QColor(245, 158, 11, 230) if is_dark else QColor(217, 119, 6, 210)
            tag_color = QColor(251, 191, 36) if is_dark else QColor(180, 83, 9)
            dot_color = QColor(245, 158, 11)
            text_color = QColor(254, 243, 199) if is_dark else QColor(120, 53, 15)
            speaker_tag = "Nikki · Thinking"
        elif self._speaker == "listening":
            bg_color = QColor(16, 36, 42, 248) if is_dark else QColor(240, 253, 250, 248)
            border_color = QColor(20, 184, 166, 230) if is_dark else QColor(13, 148, 136, 210)
            tag_color = QColor(45, 212, 191) if is_dark else QColor(15, 118, 110)
            dot_color = QColor(20, 184, 166)
            text_color = QColor(204, 251, 241) if is_dark else QColor(19, 78, 74)
            speaker_tag = "Nikki · Listening..."
        else:
            bg_color = QColor(28, 24, 45, 248) if is_dark else QColor(255, 255, 255, 248)
            border_color = QColor(192, 132, 252, 220) if is_dark else QColor(168, 85, 247, 180)
            tag_color = QColor(216, 180, 254) if is_dark else QColor(147, 51, 234)
            dot_color = QColor(168, 85, 247)
            text_color = QColor(248, 250, 252) if is_dark else QColor(30, 41, 59)
            speaker_tag = "Nikki"

        # One outline: the rounded balloon plus a tail pointing down at her.
        body = QRectF(1, 1, self.width() - 2 - _SPEECH_SHADOW, self.height() - 2 - _SPEECH_SHADOW - _SPEECH_TAIL)
        cx = body.center().x()
        balloon = QPainterPath()
        balloon.addRoundedRect(body, 12, 12)
        tail = QPainterPath()
        tail.moveTo(cx - 7, body.bottom() - 1)
        tail.lineTo(cx, body.bottom() + _SPEECH_TAIL)
        tail.lineTo(cx + 7, body.bottom() - 1)
        tail.closeSubpath()
        balloon = balloon.united(tail)

        # Soft layered drop shadow
        painter.setPen(Qt.NoPen)
        for i, alpha in enumerate((28, 16, 8)):
            painter.setBrush(QColor(10, 15, 30, alpha))
            painter.drawPath(balloon.translated(i + 1, i + 1.5))

        painter.setBrush(QBrush(bg_color))
        painter.setPen(QPen(border_color, 1.4))
        painter.drawPath(balloon)

        # Colored indicator dot next to speaker tag
        painter.setBrush(QBrush(dot_color))
        painter.setPen(Qt.NoPen)
        dot_y = _SPEECH_PADDING + 4
        painter.drawEllipse(_SPEECH_PADDING, dot_y, 6, 6)

        # Header speaker label
        painter.setFont(self._header_font)
        painter.setPen(tag_color)
        painter.drawText(_SPEECH_PADDING + 10, _SPEECH_PADDING + 10, speaker_tag)

        # Body text
        painter.setFont(self._font)
        painter.setPen(text_color)
        text_rect = self.rect().adjusted(
            _SPEECH_PADDING, _SPEECH_PADDING + 16,
            -_SPEECH_PADDING - _SPEECH_SHADOW, -_SPEECH_PADDING - _SPEECH_TAIL - _SPEECH_SHADOW,
        )
        painter.drawText(text_rect, int(Qt.TextWordWrap), self._text)


class SpeechMixin:
    """Bubble mixin: idle remarks (quips/fidgets) and the speech-bubble
    polling loop. Depends on other mixins' state/methods via self (e.g.
    self._set_action from AnimationMixin, self._settle_sitting from
    WanderMixin) -- fine once composed into one Bubble instance."""

    def _pick_varied(self, pool: list[str]) -> str:
        """random.choice(pool), but excludes whatever line was said last
        (when the pool has another option) so a 2-3 line quip pool doesn't
        visibly repeat itself back to back. Character 2.0 Phase 11: also
        prefers lines nikki/dialogue_quality.py's DialogueHistory hasn't
        seen recently (a longer, session-wide window on top of the
        immediate-last-line rule) -- still never goes silent, since
        pick_fresh() falls back to the full pool if every option was said
        recently."""
        if len(pool) > 1 and self._last_quip_text in pool:
            pool = [line for line in pool if line != self._last_quip_text]
        return self.worker.state.dialogue_history.pick_fresh(pool)

    def _maybe_quip(self) -> None:
        # Stay quiet while music plays or the interaction policy says the
        # user is focused/busy (Character 2.0 Phase 8: nikki/
        # social_awareness.py -- meeting/fullscreen/coding, replacing the
        # old fixed ("fullscreen", "coding") tuple with the richer, tested
        # policy) -- the reaction table's "long_listening"/quiet-mode
        # handling covers the occasional remark instead; this is only the
        # ambient chatter.
        verdict = self._speech_arbiter().check(
            speech_arbiter.SpeechRequest(kind="quip", text="(quip)", source="quip"),
            self._speech_signals(),
        )
        if verdict.code == "mid_typing":
            # You're mid-sentence: wait for a lull, the way a person would.
            self._quip_timer.start(_QUIP_TYPING_RETRY_MS)
            return
        if not verdict.allow:
            self._quip_timer.start(self._next_quip_delay_ms())
            return
        # Mostly a mood quip, but occasionally a stretch/yawn/hum moment.
        # Phase 8: the antic branch can also pick a weighted idle
        # activity (reading / light exercise / drawing -- chosen by
        # personality traits and needs), still through the same
        # text+audio flourish mechanism; no new animation code.
        quip_source = "quip"
        quip_cause = "I made a casual remark because we were hanging out with nothing else going on."
        if random.random() < 0.3:
            # Character 2.0 Phase 11: an occasional personal callback
            # (nikki/dialogue_quality.py) built from a known fact
            # (semantic_memory.py, Phase 6) -- "prefer callbacks when
            # memory supports them" -- before falling through to the
            # existing joke/activity/idle-antic sources.
            facts = self.worker.state.semantic_memory.facts()
            callback = dialogue_quality.callback_line(facts) if facts and random.random() < 0.25 else None
            # Funny pets turn some of these moments into an actual joke
            # instead of a stretch/yawn/activity line -- same text+audio
            # flourish, just a different line source.
            if callback:
                text = callback
                quip_source = "callback"
                quip_cause = "I brought that up as a callback to something you told me earlier."
                self.worker.state.dialogue_history.record(text)
            elif random.random() < self._personality.funny_joke_chance():
                text = jokes.random_joke()
                quip_source = "joke"
                quip_cause = "I told a joke because I was hanging out idle and felt playful."
            elif random.random() < 0.6:
                activity = activities.pick_activity(
                    self._personality.traits(), self.worker.state.needs
                )
                text = self._pick_varied(activity["lines"])
                quip_source = "activity"
                quip_cause = "I said that because I picked an idle activity while hanging out."
            else:
                text = self._pick_varied(_IDLE_ANTICS)
        else:
            text = self._pick_varied(_QUIPS[self._quip_pool()])
        self._last_quip_text = text
        self._queue_ambient_cause(quip_source, quip_cause)
        self._say_ambient(text)
        # Character 2.0 Phase 12 gap-fill: the stretch idle antic gets
        # its own real pose (generated skins only) instead of the
        # generic bow-after-quip flourish every other line gets.
        one_shot_action = "stretch" if text == _IDLE_ANTICS[0] and sprites.STRETCH else "bow"
        one_shot_clip = sprites.STRETCH if one_shot_action == "stretch" else sprites.BOW
        if (
            one_shot_clip
            and not self._is_wandering
            and self._action not in _ONE_SHOT_GESTURE_ACTIONS
            and self._admit_beat(one_shot_action)  # only when a flourish fits right now
        ):
            was_sitting = self._sitting

            def _after_one_shot() -> None:
                if was_sitting:
                    self._settle_sitting()
                # otherwise leave it to _sync_action, which picks idle/sleepy next tick

            self._sitting = False  # bow/stretch use the standing pose regardless of prior state
            self._set_action(one_shot_action, one_shot_clip, on_done=_after_one_shot)
        self._quip_timer.start(self._next_quip_delay_ms())

    def _next_quip_delay_ms(self) -> int:
        """A fresh random delay before the next unprompted remark, scaled
        by the Talkative trait -- down to half the wait at max Talkative --
        by the current interaction-policy tier (Character 2.0 Phase 8):
        shorter while the user's idle/away (more active when available),
        longer while they're focused on something (quieter when busy) --
        and by the user's own speech-frequency preference (Character 2.0
        Phase 13, user_controls.py -- a Quiet-preset pet waits longer, a
        Very-Social one shorter, regardless of everything else)."""
        base = random.randint(*_QUIP_MS) * self._personality.talkative_quip_interval_factor()
        category = social_awareness.classify_activity(self._focus_mode, datetime.now().hour)
        base *= social_awareness.quip_interval_multiplier(category)
        base *= self.worker.state.user_controls.quip_interval_factor()
        return int(base)

    def _maybe_fidget(self) -> None:
        """Polled every second: a brief wordless flourish -- "aliveness"
        between the much longer quip/wander timers -- whenever the Behavior
        Director (nikki/avatar/director.py) says one is due. How often, and
        which (a glance, a look around, turning to you, a hop, a stretch),
        come from her mode, mood and personality rather than a coin flip:
        a resting Nikki glances now and then, a playful one hops about,
        and right after a walk she looks over at you. The user's
        interaction-frequency preference scales the rhythm (ui_director.py)."""
        if (
            self._director is None
            or self.status != "idle"
            or self._drag_offset is not None
            or not self.isVisible()
            or self._is_wandering
            or self._action in _ONE_SHOT_GESTURE_ACTIONS
            or not social_awareness.allows_chatter(self._focus_mode, datetime.now().hour)
            or self._playing_dead()
            or time.monotonic() < self._dancing_until
        ):
            return
        fidget = self._director.fidget_due(self.mood, time.monotonic(), self._personality.traits())
        if fidget is not None:
            self._do_fidget(fidget)

    # -- Speech bubble / cursor-proximity reaction ---------------------------

    def _poll_speech(self) -> None:
        """Anything Nikki says, from anywhere in the app, shows up here.
        Nikki performance sync: when tts.py has a real performance timeline
        for the current line (nikki/performance.py -- built right after
        audio generation finishes, from the actual measured duration), the
        bubble reveals text progressively in step with real playback
        instead of showing the full line all at once. Falls back to the
        old full-text/estimated-hold behavior (tts.last_said) for the
        narrow window before a performance becomes available -- e.g. the
        first tick or two after say() is called, while generation is still
        running.

        Nikki Performance Controller: the ONE timeline object is also what
        drives the body -- when a new performance carries a body action
        (the emotion's choice from performance.py's matrix), it plays as
        the audio starts, and while the line is live the fallback drawn
        face wears the performance's emotion instead of the persistent
        mood, so text + voice + face + body all answer to the same clock."""
        perf = tts.current_performance
        started = tts.playback_started_at
        # The body and mouth follow the voice: live only while audio plays.
        self._voice_live = perf is not None and started is not None
        # The mouth follows what you hear: the speaker's buffering delays
        # the sound a little behind the moment playback started.
        heard_s = time.monotonic() - started - tts.output_latency_s if self._voice_live else 0.0
        self._mouth_level = performance.mouth_level(perf, heard_s) if self._voice_live else 0.0
        self._mouth_open = self._voice_live and performance.mouth_open(perf, heard_s)
        if perf is not None and started is None:
            # Playback for the current line finished (or was cut off by
            # stop_speaking) -- the performance's transient emotion is no
            # longer live, so the drawn face falls back to the persistent
            # mood.
            self._performance_mood = None
        if perf is not None and started is not None:
            if perf is not self._active_performance:
                self._active_performance = perf
                self._last_shown_speech = perf.text
                hold_s = min(_SPEECH_DISPLAY_MAX_S, max(_SPEECH_DISPLAY_MIN_S, perf.duration_s + _SPEECH_DISPLAY_PAD_S))
                self._speech_hide_timer.start(int(hold_s * 1000))
                if perf.body:
                    self._play_performance_body(perf.body, intensity=perf.intensity or 1.0)
                self._performance_mood = perf.mood
            elapsed = time.monotonic() - started
            self._update_speech_text(performance.revealed_text(perf, elapsed))
            return
        if tts.is_busy() and tts.voice_available():
            return
        if tts.last_said and tts.last_said != self._last_shown_speech:
            self._last_shown_speech = tts.last_said
            self._active_performance = None
            self._show_speech(tts.last_said)
        elif self._speech.isVisible():
            self._reposition_speech()

    # -- Nikki Performance Controller: body action for the current line ----

    # body action name -> sprites clip attribute. Every one is a real,
    # existing one-shot clip (generated skins ship all of them; the built-in
    # sheet degrades to no flourish when a clip is missing, guarded per
    # action below). "jump" is special-cased: it's the paint-only happy hop
    # (_bounce_start), which works on every sheet.
    _BODY_CLIP_ATTR = {
        "cheer": "CHEER",
        "wave": "WAVE",
        "sad": "SAD",
        "thank_you": "THANK_YOU",
        "tease": "TEASE",
        "apology": "APOLOGY",
        "stretch": "STRETCH",
        "turn": "TURN",
    }

    def _play_performance_body(self, body: str, intensity: float = 1.0) -> None:
        """Plays the performance's body action as its audio starts -- the
        emotion's chosen flourish (performance.py's matrix), driven by the
        shared timeline instead of a separate timer. The guards mirror the
        other one-shot call sites (ui_reactions.py's sulk/celebrate): never
        yank out of a higher-priority state (listening, a REACTING
        flourish), being held, a walk, a dance, or another gesture already
        mid-play -- a line spoken over any of those just keeps the existing
        pose, exactly as before."""
        if body == "jump":
            self._admit_beat("hop", reactive=True)
            self._bounce_start = time.monotonic()
            # The line's intensity scales the hop (see _bounce_offset); a
            # plain click/petted reaction that never went through a
            # performance keeps the default full-strength 1.0.
            self._bounce_intensity = intensity
            return
        if (
            self.status in ("listening", "reacting")
            or self._drag_offset is not None
            or self._is_wandering
            or self._playing_dead()
            or time.monotonic() < self._dancing_until
            or self._action in _ONE_SHOT_BODY_ACTIONS
        ):
            return
        clip = getattr(sprites, self._BODY_CLIP_ATTR[body], None) if body in self._BODY_CLIP_ATTR else None
        if not clip:
            return
        if not self._admit_beat(body, reactive=True):  # recorded; seated, a nod instead
            return
        was_sitting = self._sitting
        self._sitting = False  # gesture clips use the standing pose regardless of prior state

        def _after_one_shot() -> None:
            if was_sitting:
                self._settle_sitting()
            # otherwise leave it to _sync_action, which picks the mood base
            # clip next tick

        self._set_action(body, clip, on_done=_after_one_shot)

    def _show_user_speech(self, text: str) -> None:
        """Display what the user said in the SpeechBubble so they immediately see
        Nikki heard and transcribed their input."""
        if not text or not self.isVisible():
            return
        anchor = self._speech_anchor()
        self._speech.show_text(text, anchor.x(), anchor.y(), speaker="user")
        self._speech_hide_timer.start(3500)

    def _show_thinking_speech(self) -> None:
        """Show visual thinking state in the speech balloon while AI processes."""
        if not self.isVisible():
            return
        anchor = self._speech_anchor()
        self._speech.show_thinking(anchor.x(), anchor.y())
        self._speech_hide_timer.start(9000)

    def _on_thinking_ended_speech(self) -> None:
        """Clear thinking bubble if AI went idle without speaking."""
        if getattr(self._speech, "_is_thinking", False):
            self._speech.hide()

    def _show_listening_speech(self) -> None:
        """Show visual listening state in the speech balloon when Nikki awaits an answer."""
        if not self.isVisible():
            return
        anchor = self._speech_anchor()
        self._speech.show_listening(anchor.x(), anchor.y())
        self._speech_hide_timer.start(8000)

    def _on_listening_ended_speech(self) -> None:
        """Clear listening bubble when listening completes."""
        if getattr(self._speech, "_is_listening", False):
            self._speech.hide()

    def _update_speech_text(self, text: str) -> None:
        """Repaints the bubble only when the revealed substring actually
        grew (SpeechBubble.show_text resizes/repositions on every call, so
        calling it every ~33ms tick with an unchanged string would just be
        wasted layout work)."""
        if (
            text == self._speech._text
            and self._speech.isVisible()
            and getattr(self._speech, "_speaker", None) == "nikki"
            and not getattr(self._speech, "_is_thinking", False)
        ):
            self._reposition_speech()
            return
        anchor = self._speech_anchor()
        self._speech.show_text(text, anchor.x(), anchor.y(), speaker="nikki", is_thinking=False)

    def _show_speech(self, text: str) -> None:
        anchor = self._speech_anchor()
        self._speech.show_text(text, anchor.x(), anchor.y(), speaker="nikki", is_thinking=False)
        self._speech_hide_timer.start(int(_speech_display_seconds(text) * 1000))

    def _reposition_speech(self) -> None:
        anchor = self._speech_anchor()
        self._speech.reposition(anchor.x(), anchor.y())

    def _speech_anchor(self) -> QPoint:
        """Just above her head. The sprite's head is at the top of its
        frame; the 3D window keeps headroom above her for raised arms, so
        there the bubble comes down to where her hair is."""
        drop = int(self.height() * _HEAD_TOP_3D) if getattr(self, "_avatar_3d", None) is not None else 0
        return self.mapToGlobal(QPoint(self.width() // 2, drop))

    def _quip_pool(self) -> str:
        """Which mood's quip pool an idle remark draws from: what she's
        doing (her current goal) wins over the ambient mood, so a napping
        Nikki never pipes up with a playful "let's play!" (M2)."""
        daily_life = getattr(getattr(self.worker, "state", None), "daily_life", None)
        goal = daily_life.current_goal if daily_life is not None else None
        if goal in (goals.REST, goals.NAP):
            return "sleepy"
        if goal == goals.PLAY:
            return "playful"
        if goal in (goals.EXPLORE, goals.OBSERVE, goals.PEEK_AT_WINDOW):
            return "curious"
        return self.mood

    def _speech_arbiter(self) -> speech_arbiter.SpeechArbiter:
        orch = getattr(getattr(self, "worker", None), "orchestrator", None)
        arbiter = getattr(orch, "arbiter", None)
        if arbiter is not None:
            return arbiter
        fallback = getattr(self, "_fallback_speech_arbiter", None)
        if fallback is None:
            fallback = speech_arbiter.SpeechArbiter()
            self._fallback_speech_arbiter = fallback
        return fallback

    def _speech_signals(self) -> speech_arbiter.SpeechSignals:
        worker = getattr(self, "worker", None)
        state = getattr(worker, "state", None)
        context = getattr(worker, "context", None)
        availability = getattr(state, "availability", None)
        now = time.time()
        focus_mode = getattr(context, "focus_mode", None) or getattr(self, "_focus_mode", "normal")
        if hasattr(self, "_ambient_gate_open") and hasattr(self, "_drag_offset"):
            tier_ok = self._ambient_gate_open()
        else:
            tier_ok = getattr(self, "status", "idle") == "idle" and getattr(self, "_drag_offset", None) is None
        last_ambient = getattr(self, "_last_ambient_speech_at", float("-inf"))
        since_unprompted_s = time.monotonic() - last_ambient if last_ambient > 0 else float("inf")
        director = getattr(self, "_director", None)
        user_controls = getattr(state, "user_controls", None)
        daily_life = getattr(state, "daily_life", None)
        threads_store = getattr(state, "threads", None)
        open_q = threads_store.active(now) if hasattr(threads_store, "active") else None
        try:
            performing = bool(self._playing_dead()) if hasattr(self, "_playing_dead") else False
        except AttributeError:
            performing = time.monotonic() < getattr(self, "_dying_until", 0.0)
        try:
            visible = bool(self.isVisible()) if hasattr(self, "isVisible") else True
        except RuntimeError:
            visible = True
        return speech_arbiter.SpeechSignals(
            now=now,
            tier_ok=tier_ok,
            performing=performing,
            visible=visible,
            away=bool(getattr(availability, "away", False)),
            idle=bool(getattr(availability, "idle", False)),
            in_meeting=bool(getattr(state, "meeting", None)),
            focus_mode=focus_mode,
            music_playing=bool(getattr(context, "music_playing", False)),
            since_unprompted_s=since_unprompted_s,
            speech_factor=float(user_controls.quip_interval_factor()) if hasattr(user_controls, "quip_interval_factor") else 1.0,
            goal=getattr(daily_life, "current_goal", None),
            last_return_at=float(getattr(availability, "last_return_at", 0.0)),
            chatter_ok=social_awareness.allows_chatter(focus_mode, datetime.now().hour),
            director_may_quip=bool(director.may_quip()) if director is not None else True,
            muted=bool(getattr(state, "muted", False)),
            question_pending=open_q is not None and (now - open_q.opened_at) < 120.0,
            input_quiet_s=session_watch.idle_seconds(),
        )

    def _queue_ambient_cause(self, source: str, cause: str) -> None:
        self._pending_ambient_cause = (source, cause)

    def _pop_ambient_cause(self) -> tuple[str, str]:
        pending = getattr(self, "_pending_ambient_cause", None)
        self._pending_ambient_cause = None
        return pending if pending is not None else ("ambient", "")

    def _say_ambient(self, text: str | None, mood: str | None = None) -> bool:
        """Speaks `text` through the unified speak-or-not arbiter. Returns
        whether it actually spoke."""
        source, cause = self._pop_ambient_cause()
        if not text:
            return False
        verdict = self._speech_arbiter().evaluate(
            speech_arbiter.SpeechRequest(kind="ambient", text=text, source=source, cause=cause),
            self._speech_signals(),
        )
        if not verdict.allow:
            debug_log.log("speech", spoke=False, code=verdict.code, reason=verdict.reason, text=text)
            return False
        self._speak_unprompted(text, mood, reason=verdict.reason)
        return True

    def _speak_unprompted(self, text: str, mood: str | None = None, reason: str = "ambient") -> None:
        """Speaks one line Nikki says on her own -- the shared path for
        in-the-moment ambient remarks (_say_ambient, after its gap check)
        and for the agenda's deliveries (ui_agenda.py, which the brain has
        already gated). Restarts the ambient gap either way, so a quip
        never lands right on top of a reminder, and counts the line for
        the HUD's lines-per-hour."""
        self._last_ambient_speech_at = time.monotonic()
        debug_log.log("speech", spoke=True, reason=reason, text=text)
        agenda = getattr(getattr(self.worker, "state", None), "agenda", None)
        if agenda is not None:
            agenda.note_unprompted()
        self.worker.bus.publish("state_changed", status="speaking")

        def _speak_and_return() -> None:
            # Character 2.0 Phase 10 + Performance Controller: one perform()
            # call, one emotion -- voice delivery, body action (rides the
            # shared timeline so it plays as the audio starts, see
            # _play_performance_body for the guards), and intensity, all
            # resolved from the emotion by tts.perform.
            tts.perform(text, mood or self.mood, traits=self._personality.traits())
            # Only revert to idle if nothing higher-priority (e.g. a REACTING
            # flourish that started while this line was still in flight, see
            # ui_reactions.py's celebrate/die/sulk branches) has already
            # taken over -- otherwise this would end that flourish early.
            if self.status == "speaking":
                self.worker.bus.publish("state_changed", status="idle")

        threading.Thread(target=_speak_and_return, daemon=True).start()
