"""SpeechBubble widget + the Bubble speech/idle-remark behavior (quips,
fidgets, the floating text balloon) -- split out of ui.py verbatim."""
from __future__ import annotations

import random
import threading
import time
from datetime import datetime

from PySide6.QtCore import QPoint, QPropertyAnimation, QRectF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from nikki.ai import dialogue_quality, goals, social_awareness
from nikki.avatar import performance, sprites
from nikki.companion import activities, jokes, session_watch
from nikki.core import debug_log, speech_arbiter
from nikki.interaction import tts
from nikki.avatar.animation_registry import ONE_SHOT_BODY_ACTIONS as _ONE_SHOT_BODY_ACTIONS
from nikki.avatar.animation_registry import ONE_SHOT_GESTURE_ACTIONS as _ONE_SHOT_GESTURE_ACTIONS
from nikki.ai.moods import QUIPS as _QUIPS

_SPEECH_DISPLAY_MIN_S = 2.0
_SPEECH_DISPLAY_MAX_S = 12.0
_SPEECH_DISPLAY_PAD_S = 0.6
_SPEECH_MAX_WIDTH = 300
_SPEECH_MIN_WIDTH = 70
_SPEECH_PADDING_X = 14
_SPEECH_PADDING_Y = 10
_SPEECH_TAIL = 10
_SPEECH_SHADOW = 4
_HEADER_H = 18
_DOTS_H = 18
_CORNER = 18
_FADE_MS = 160
_GLIDE = 0.35
_SNAP_PX = 240
_HEAD_GAP = 6
_HEAD_TOP_STANDING = 0.26
_HEAD_TOP_SITTING = 0.46
_HEAD_MEASURE_S = 0.4
_SEATED_ACTIONS = ("sit", "sitting", "sit_down", "chair", "sit_chair", "sit_sleep", "sleep", "sleepy")

_QUIP_MS = (480_000, 1_200_000)
_QUIP_TYPING_RETRY_MS = 4_000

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
    """The balloon above Nikki's head while she or you speak. It points at
    her head wherever it is (standing, sitting, perched), glides after it,
    fades in and out, and stays on screen."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._text = ""
        self._speaker = "nikki"
        self._is_thinking = False
        self._is_listening = False
        self._font = QFont("Segoe UI", 10)
        self._font.setStyleStrategy(QFont.PreferAntialias)
        self._header_font = QFont("Segoe UI", 8)
        self._header_font.setWeight(QFont.DemiBold)
        self._header_font.setStyleStrategy(QFont.PreferAntialias)
        self._max_width = _SPEECH_MAX_WIDTH
        self._tail_x = 0.0
        self._target: QPoint | None = None
        self._phase = 0
        self._dots = QTimer(self)
        self._dots.setInterval(320)
        self._dots.timeout.connect(self._step_dots)
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(_FADE_MS)
        self._fade.finished.connect(self._after_fade)
        self._fading_out = False
        self.hide()

    def set_large_target(self, on: bool) -> None:
        self._font.setPointSize(13 if on else 10)
        self._header_font.setPointSize(10 if on else 8)
        self._max_width = 400 if on else _SPEECH_MAX_WIDTH

    def _animated(self) -> bool:
        return self._is_thinking or self._speaker == "listening"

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
        if speaker != "listening":
            self._is_listening = False
        metrics = QFontMetrics(self._font)
        max_w = getattr(self, "_max_width", _SPEECH_MAX_WIDTH)
        bounds = metrics.boundingRect(0, 0, max_w, 1000, int(Qt.TextWordWrap), text)
        header_w = QFontMetrics(self._header_font).horizontalAdvance(self._header()) + 22
        body_h = _DOTS_H if is_thinking else bounds.height()
        width = max(_SPEECH_MIN_WIDTH, bounds.width(), header_w) + _SPEECH_PADDING_X * 2 + _SPEECH_SHADOW * 2
        height = body_h + _SPEECH_PADDING_Y * 2 + _HEADER_H + _SPEECH_TAIL + _SPEECH_SHADOW // 2 + 2
        was_shown = self.isVisible() and not self._fading_out
        self.resize(width, height)
        self._place(QPoint(anchor_global_x, anchor_global_y), glide=was_shown)
        if self._animated():
            if not self._dots.isActive():
                self._dots.start()
        else:
            self._dots.stop()
        if not was_shown:
            self._fade_to(1.0, start=0.0)
        self.show()
        self.raise_()
        self.update()

    def show_thinking(self, anchor_global_x: int, anchor_global_y: int) -> None:
        self._is_listening = False
        self.show_text("Thinking", anchor_global_x, anchor_global_y, speaker="nikki", is_thinking=True)

    def show_listening(self, anchor_global_x: int, anchor_global_y: int) -> None:
        self._is_thinking = False
        self._is_listening = True
        self.show_text("Go ahead, I'm listening", anchor_global_x, anchor_global_y, speaker="listening")

    def reposition(self, anchor_global_x: int, anchor_global_y: int) -> None:
        self._place(QPoint(anchor_global_x, anchor_global_y), glide=True)

    def fade_out(self) -> None:
        if not self.isVisible() or self._fading_out:
            return
        self._fading_out = True
        self._dots.stop()
        self._fade_to(0.0)

    def hide(self) -> None:
        self._fade.stop()
        self._fading_out = False
        self._dots.stop()
        super().hide()

    def _fade_to(self, value: float, start: float | None = None) -> None:
        self._fade.stop()
        if value > 0:
            self._fading_out = False
        self._fade.setStartValue(self.windowOpacity() if start is None else start)
        self._fade.setEndValue(value)
        self._fade.start()

    def _after_fade(self) -> None:
        if self._fading_out:
            self.hide()
            self.setWindowOpacity(1.0)

    def _step_dots(self) -> None:
        if not self.isVisible():
            self._dots.stop()
            return
        self._phase = (self._phase + 1) % 3
        self.update()

    def _place(self, anchor: QPoint, glide: bool) -> None:
        w, h = self.width(), self.height()
        x = anchor.x() - w // 2
        y = anchor.y() - h
        screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            x = max(area.left() + 4, min(x, area.right() - w - 4))
            y = max(area.top() + 4, y)
        target = QPoint(x, y)
        here = self.pos()
        far = abs(target.x() - here.x()) + abs(target.y() - here.y())
        if glide and self.isVisible() and 2 < far < _SNAP_PX:
            target = QPoint(round(here.x() + (target.x() - here.x()) * _GLIDE),
                            round(here.y() + (target.y() - here.y()) * _GLIDE))
        tail_x = float(min(max(anchor.x() - target.x(), _CORNER + 10), w - _CORNER - 10 - _SPEECH_SHADOW))
        if target != here or tail_x != self._tail_x:
            self._tail_x = tail_x
            self.move(target)
            self.update()

    def _header(self) -> str:
        if self._speaker == "user":
            return "You"
        if self._is_thinking:
            return "Nikki is thinking"
        if self._speaker == "listening":
            return "Nikki is listening"
        return "Nikki"

    def _colors(self) -> tuple[QColor, QColor, QColor, QColor]:
        from nikki.ui import theme

        dark = theme.system_is_dark()
        if self._speaker == "user":
            return QColor("#3e91ff"), QColor("#dce9ff"), QColor("#ffffff"), QColor("#ffffff")
        accent = QColor("#f2a93b") if self._is_thinking else QColor("#2fbf9f") if self._speaker == "listening" else QColor("#3e91ff")
        if dark:
            return QColor(28, 28, 30, 246), accent, QColor("#fafafa"), accent
        return QColor(255, 255, 255, 250), accent, QColor("#1c1c1e"), accent

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        fill, tag, ink, dot = self._colors()
        s = _SPEECH_SHADOW
        body = QRectF(s, s // 2, self.width() - s * 2, self.height() - s // 2 - 2 - _SPEECH_TAIL)
        tail_x = self._tail_x or body.center().x()
        balloon = QPainterPath()
        balloon.addRoundedRect(body, _CORNER, _CORNER)
        tail = QPainterPath()
        tail.moveTo(tail_x - 8, body.bottom() - 2)
        tail.quadTo(tail_x - 1, body.bottom() + _SPEECH_TAIL * 0.6, tail_x + 1, body.bottom() + _SPEECH_TAIL)
        tail.quadTo(tail_x + 3, body.bottom() + _SPEECH_TAIL * 0.4, tail_x + 9, body.bottom() - 2)
        tail.closeSubpath()
        balloon = balloon.united(tail)

        painter.setPen(Qt.NoPen)
        for i, alpha in enumerate((34, 20, 10)):
            painter.setBrush(QColor(0, 0, 0, alpha))
            painter.drawPath(balloon.translated(0, i + 1.0))
        painter.setBrush(QBrush(fill))
        if self._speaker == "user":
            painter.setPen(Qt.NoPen)
        else:
            painter.setPen(QPen(QColor(255, 255, 255, 22) if fill.lightness() < 128 else QColor(0, 0, 0, 18), 1.0))
        painter.drawPath(balloon)

        left = body.left() + _SPEECH_PADDING_X
        top = body.top() + _SPEECH_PADDING_Y
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(dot))
        painter.drawEllipse(QRectF(left, top + 4, 7, 7))
        painter.setFont(self._header_font)
        painter.setPen(tag)
        painter.drawText(QRectF(left + 12, top - 1, body.width(), _HEADER_H), int(Qt.AlignLeft | Qt.AlignTop), self._header())

        text_top = top + _HEADER_H
        if self._is_thinking:
            for i in range(3):
                lift = 3 if i == self._phase else 0
                shade = QColor(ink)
                shade.setAlpha(235 if i == self._phase else 110)
                painter.setBrush(shade)
                painter.setPen(Qt.NoPen)
                painter.drawEllipse(QRectF(left + 2 + i * 15, text_top + 7 - lift, 8, 8))
            return
        painter.setFont(self._font)
        painter.setPen(ink)
        text = self._text
        if self._speaker == "listening":
            text = text + " " + "·" * (self._phase + 1)
        painter.drawText(
            QRectF(left, text_top, body.width() - _SPEECH_PADDING_X * 2, body.bottom() - text_top - _SPEECH_PADDING_Y + 4),
            int(Qt.TextWordWrap), text,
        )


def _measure_head_top(view) -> float | None:
    """The first row from the top where her body shows in the 3D frame, as a
    share of its height; None when the frame is empty or not see-through."""
    try:
        import numpy as np

        image = view.grabFramebuffer()
        if image.isNull():
            return None
        image = image.convertToFormat(image.Format.Format_RGBA8888)
        w, h = image.width(), image.height()
        rows = np.frombuffer(image.constBits(), np.uint8, count=image.sizeInBytes()).reshape(h, image.bytesPerLine())
        alpha = rows[:, 3: w * 4: 4][:, w // 5: w - w // 5]
        solid = np.nonzero((alpha > 40).any(axis=1))[0]
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ui.ui_speech:298", _nikki_exc)
        return None
    if solid.size == 0 or solid[0] <= h * 0.02:
        return None
    return float(solid[0]) / h


class SpeechMixin:
    """Bubble mixin: idle remarks (quips/fidgets) and the speech-bubble
    polling loop. Depends on other mixins' state/methods via self (e.g.
    self._set_action from AnimationMixin, self._settle_sitting from
    WanderMixin) -- fine once composed into one Bubble instance."""

    def _pick_varied(self, pool: list[str]) -> str:
        """random.choice(pool), but excludes whatever line was said last
        (when the pool has another option) so a 2-3 line quip pool doesn't
        visibly repeat itself back to back. Character 2.0 Phase 11: also
        prefers lines nikki/ai/dialogue_quality.py's DialogueHistory hasn't
        seen recently (a longer, session-wide window on top of the
        immediate-last-line rule) -- still never goes silent, since
        pick_fresh() falls back to the full pool if every option was said
        recently."""
        if len(pool) > 1 and self._last_quip_text in pool:
            pool = [line for line in pool if line != self._last_quip_text]
        return self.worker.state.dialogue_history.pick_fresh(pool)

    def _maybe_quip(self) -> None:
        verdict = self._speech_arbiter().check(
            speech_arbiter.SpeechRequest(kind="quip", text="(quip)", source="quip"),
            self._speech_signals(),
        )
        if verdict.code == "mid_typing":
            self._quip_timer.start(_QUIP_TYPING_RETRY_MS)
            return
        if not verdict.allow:
            self._quip_timer.start(self._next_quip_delay_ms())
            return
        quip_source = "quip"
        quip_cause = "I made a casual remark because we were hanging out with nothing else going on."
        if random.random() < 0.3:
            facts = self.worker.state.semantic_memory.facts()
            callback = dialogue_quality.callback_line(facts) if facts and random.random() < 0.25 else None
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
        one_shot_action = "stretch" if text == _IDLE_ANTICS[0] and sprites.STRETCH else "bow"
        one_shot_clip = sprites.STRETCH if one_shot_action == "stretch" else sprites.BOW
        if (
            one_shot_clip
            and not self._is_wandering
            and self._action not in _ONE_SHOT_GESTURE_ACTIONS
            and self._admit_beat(one_shot_action)
        ):
            was_sitting = self._sitting

            def _after_one_shot() -> None:
                if was_sitting:
                    self._settle_sitting()

            self._sitting = False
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

    def _poll_speech(self) -> None:
        """Anything Nikki says, from anywhere in the app, shows up here.
        Nikki performance sync: when tts.py has a real performance timeline
        for the current line (nikki/avatar/performance.py -- built right after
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
        self._voice_live = perf is not None and started is not None
        heard_s = time.monotonic() - started - tts.output_latency_s if self._voice_live else 0.0
        self._mouth_level = performance.mouth_level(perf, heard_s) if self._voice_live else 0.0
        self._mouth_open = self._voice_live and performance.mouth_open(perf, heard_s)
        if perf is not None and started is None:
            self._performance_mood = None
        if perf is not None and started is not None:
            now = time.monotonic()
            if perf is not self._active_performance:
                self._active_performance = perf
                self._last_shown_speech = perf.text
                hold_s = min(_SPEECH_DISPLAY_MAX_S, max(_SPEECH_DISPLAY_MIN_S, perf.duration_s + _SPEECH_DISPLAY_PAD_S))
                self._speech_hide_timer.start(int(hold_s * 1000))
                last_body = getattr(self, "_last_perf_body", None)
                last_live = getattr(self, "_last_perf_live_at", 0.0)
                same_streamed_flourish = bool(perf.body and perf.body == last_body and (now - last_live) < 1.5)
                if perf.body and not same_streamed_flourish:
                    self._play_performance_body(perf.body, intensity=perf.intensity or 1.0)
                self._last_perf_body = perf.body
                self._performance_mood = perf.mood
            self._last_perf_live_at = now
            self._update_speech_text(performance.revealed_text(perf, heard_s))
            return
        if tts.is_busy() and tts.voice_available():
            return
        if tts.last_said and tts.last_said != self._last_shown_speech:
            self._last_shown_speech = tts.last_said
            self._active_performance = None
            self._show_speech(tts.last_said)
        elif self._speech.isVisible():
            self._reposition_speech()

    _BODY_CLIP_ATTR = {
        "cheer": "CHEER",
        "wave": "WAVE",
        "sad": "SAD",
        "thank_you": "THANK_YOU",
        "tease": "TEASE",
        "apology": "APOLOGY",
        "stretch": "STRETCH",
        "turn": "TURN",
        "bow": "BOW",
        "agree": "BOW",
        "nod": "BOW",
        "dance": "DANCE",
        "celebrate": "CHEER",
        "sulk": "SAD",
        "shrug": "APOLOGY",
        "tilt_head": "TURN",
        "surprised": "SHOCKED",
        "spin": "TURN",
        "slide": "TURN",
        "die": "SLEEPY",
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
        if body in ("jump", "bounce"):
            self._admit_beat("hop", reactive=True)
            self._bounce_start = time.monotonic()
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
        clip_attr = self._BODY_CLIP_ATTR.get(body)
        if not clip_attr:
            return
        clip = sprites.gesture_clip(clip_attr)
        has_3d = getattr(self, "_avatar_3d", None) is not None
        if not clip:
            if not has_3d:
                if self._admit_beat("hop", reactive=True):
                    self._bounce_start = time.monotonic()
                    self._bounce_intensity = intensity
                return
            clip = sprites.IDLE
        if has_3d:
            action_name = "agree" if body == "nod" else ("dead" if body == "die" else body)
        else:
            alias = performance.BODY_ACTION_ALIASES.get(body, body)
            action_name = "bow" if alias == "agree" else ("turn" if alias == "spin" else alias)
        if not self._admit_beat(action_name, reactive=True):
            return
        was_sitting = self._sitting
        self._sitting = False

        def _after_one_shot() -> None:
            if was_sitting:
                self._settle_sitting()

        self._set_action(action_name, clip, on_done=_after_one_shot)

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

    def _hide_speech_softly(self) -> None:
        fade = getattr(self._speech, "fade_out", None)
        if fade is not None:
            fade()
        else:
            self._speech.hide()

    def _show_speech(self, text: str) -> None:
        anchor = self._speech_anchor()
        self._speech.show_text(text, anchor.x(), anchor.y(), speaker="nikki", is_thinking=False)
        self._speech_hide_timer.start(int(_speech_display_seconds(text) * 1000))

    def _reposition_speech(self) -> None:
        anchor = self._speech_anchor()
        self._speech.reposition(anchor.x(), anchor.y())

    def _speech_anchor(self) -> QPoint:
        """Just above the top of her head, wherever it is right now. In 3D
        that is read from the rendered frame, so the balloon drops when she
        sits and rises when she stands; the sprite's head is at the top of
        its frame."""
        view = getattr(self, "_avatar_3d", None)
        if view is None:
            return self.mapToGlobal(QPoint(self.width() // 2, 0))
        top = self._head_top(view)
        return view.mapToGlobal(QPoint(view.width() // 2, max(0, int(view.height() * top) - _HEAD_GAP)))

    def _head_top(self, view) -> float:
        """Share of the 3D view's height above the top of her head, measured
        from the frame at most every _HEAD_MEASURE_S, with a pose guess when
        the frame can't be read."""
        now = time.monotonic()
        action = getattr(self, "_action", "")
        seated = bool(getattr(self, "_sitting", False)) or action in _SEATED_ACTIONS
        cached = getattr(self, "_head_cache", None)
        if cached is not None and cached[1] == seated and now - cached[2] < _HEAD_MEASURE_S:
            return cached[0]
        top = _measure_head_top(view)
        if top is None:
            top = _HEAD_TOP_SITTING if seated else _HEAD_TOP_STANDING
        self._head_cache = (top, seated, now)
        return top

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
            deep_focus=getattr(getattr(state, "situation", None), "focus_state", None) == "deep",
            since_user_spoke_s=speech_arbiter.since_user_spoke(state),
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

    def _speak_unprompted(
        self,
        text: str,
        mood: str | None = None,
        reason: str = "ambient",
        on_spoken=None,
        on_error=None,
        before_playback=None,
        on_uncertain=None,
    ) -> None:
        """Speaks one line Nikki says on her own -- the shared path for
        in-the-moment ambient remarks (_say_ambient, after its gap check)
        and for the agenda's deliveries (ui_agenda.py, which the brain has
        already gated). Restarts the ambient gap either way, so a quip
        never lands right on top of a reminder, and counts the line for
        the HUD's lines-per-hour."""
        self._last_ambient_speech_at = time.monotonic()
        debug_log.log("speech", spoke=True, reason=reason, text=text)
        worker = getattr(self, "worker", None)
        if worker is not None and not getattr(worker, "_in_conversation", False):
            state = getattr(worker, "state", None)
            threads_store = getattr(state, "threads", None)
            has_thread = threads_store is not None and threads_store.active() is not None
            if not has_thread:
                if state is not None and hasattr(state, "suppress_question_for"):
                    state.suppress_question_for(text)
                if hasattr(worker, "_suppress_question_for"):
                    worker._suppress_question_for(text)
        agenda = getattr(getattr(self.worker, "state", None), "agenda", None)
        if agenda is not None:
            agenda.note_unprompted()
        self.worker.bus.publish("state_changed", status="speaking")

        def _speak_and_return() -> None:
            output_authorized = False

            def authorize_output():
                nonlocal output_authorized
                output_authorized = before_playback()
                return output_authorized

            try:
                tts.clear_last_outcome()
                options = {"before_playback": authorize_output} if before_playback is not None else {}
                tts.perform(text, mood or self.mood, traits=self._personality.traits(), **options)
                outcome = tts.last_outcome()
                if outcome is not None and outcome.ok:
                    if on_spoken is not None:
                        on_spoken()
                else:
                    status = outcome.status if outcome is not None else "unknown"
                    detail = outcome.detail if outcome is not None else "tts_outcome_missing"
                    debug_log.log("tts", action="unprompted_outcome", status=status, detail=detail)
                    uncertain = status in ("unknown", tts.OUTCOME_UNCERTAIN) or detail in (
                        "interrupted_during_playback", "tts_uncompleted",
                    )
                    callback = on_uncertain if uncertain and on_uncertain is not None else on_error
                    if callback is not None:
                        callback(RuntimeError(detail or f"tts_{status}"))
            except Exception as exc:
                debug_log.log("tts", action="unprompted_error", error=type(exc).__name__)
                callback = on_uncertain if output_authorized and on_uncertain is not None else on_error
                if callback is not None:
                    callback(exc)
            finally:
                if self.status == "speaking":
                    self.worker.bus.publish("state_changed", status="idle")

        threading.Thread(target=_speak_and_return, daemon=True).start()
